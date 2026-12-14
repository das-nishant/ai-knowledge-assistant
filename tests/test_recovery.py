from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import test_api as fixtures
from app.api import document
from app.models.document import Document


class RecoveryTests(unittest.TestCase):
    def test_only_stale_processing_rows_are_recovered_once(self):
        fixtures.Base.metadata.drop_all(fixtures.TEST_ENGINE)
        fixtures.Base.metadata.create_all(fixtures.TEST_ENGINE)
        with TemporaryDirectory() as folder, patch.object(document, "load_pdf", return_value=[1]), \
             patch.object(document, "collection_available", return_value=True), \
             patch.object(document, "create_vectorstore") as index:
            path = Path(folder) / "notes.pdf"
            path.touch()
            with fixtures.TestingSessionLocal() as db:
                for i, status in enumerate(["processing", "processing", "processing", "deleting", "indexed"]):
                    db.add(Document(id=i+1, user_id=1, filename=path.name, status=status,
                        filepath=str(path) if i else str(path) + ".missing", vector_collection_id="original",
                        uploaded_at=datetime.now(timezone.utc) - timedelta(minutes=0 if i == 2 else 10)))
                db.commit()
            with self.assertLogs("uvicorn.error.assistant", level="WARNING") as logs:
                cursor = document.resume_indexing(batch_size=1)
            self.assertIn("index_recovery_deferred", logs.output[0])
            self.assertNotIn(folder, logs.output[0])
            index.assert_not_called()
            document.resume_indexing(cursor)
            document.resume_indexing()
            index.assert_called_once()
            self.assertEqual(index.call_args.kwargs["expected_collection"], "original")
            with fixtures.TestingSessionLocal() as db:
                self.assertEqual(db.get(Document, 2).status, "indexed")
                self.assertEqual(db.get(Document, 1).status, "processing")
            restored = Path(str(path) + ".missing")
            restored.touch()
            with patch.object(Path, "is_file", side_effect=PermissionError):
                document.resume_indexing()
            document.resume_indexing()
            self.assertEqual(index.call_count, 2)
            with fixtures.TestingSessionLocal() as db:
                self.assertEqual(db.get(Document, 1).status, "indexed")
