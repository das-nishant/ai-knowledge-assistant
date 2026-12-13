import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_api as fixtures
from app.api import document
from app.models.document import Document


class CleanupTests(unittest.TestCase):
    def test_retry_skips_active_documents_and_advances_past_failures(self):
        fixtures.Base.metadata.drop_all(fixtures.TEST_ENGINE)
        fixtures.Base.metadata.create_all(fixtures.TEST_ENGINE)
        with TemporaryDirectory() as folder, patch.object(
            document, "delete_document_vectors", side_effect=[False, True, True]
        ) as delete:
            paths = [Path(folder) / f"{i}.pdf" for i in range(3)]
            with fixtures.TestingSessionLocal() as db:
                for i, path in enumerate(paths):
                    path.touch()
                    db.add(Document(id=i+1, filename=path.name, filepath=str(path),
                                    status="indexed" if i == 1 else "deleting"))
                db.commit()
            cursor = document.retry_pending_deletions(batch_size=1)
            self.assertEqual(cursor, 1)
            self.assertTrue(paths[0].exists())
            paths[2].unlink()
            self.assertEqual(document.retry_pending_deletions(cursor), 0)
            document.retry_pending_deletions()
            self.assertEqual(delete.call_count, 3)
            self.assertTrue(paths[1].exists())
            self.assertFalse(paths[0].exists())
            with fixtures.TestingSessionLocal() as db:
                self.assertEqual(db.query(Document).one().id, 2)
