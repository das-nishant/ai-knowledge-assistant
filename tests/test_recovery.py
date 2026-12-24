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
             patch.object(document, "prepare_index") as index:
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

    def test_stale_preparation_never_writes_vectors(self):
        from unittest.mock import Mock
        from app.services import document_service

        for change in ({"status": "deleting"}, {"index_key": "newer"}):
            with self.subTest(change=change), fixtures.TestingSessionLocal() as db:
                fixtures.Base.metadata.drop_all(fixtures.TEST_ENGINE)
                fixtures.Base.metadata.create_all(fixtures.TEST_ENGINE)
                doc = Document(id=1, user_id=1, filename="notes.txt", filepath="notes.txt",
                               status="indexed", index_key="original", vector_collection_id="col")
                db.add(doc)
                db.commit()
                db.refresh(doc)
                document_service.release_for_indexing(db, doc)
                write = Mock()

                def prepare(**kwargs):
                    self.assertFalse(db.in_transaction())
                    with fixtures.TestingSessionLocal.begin() as other:
                        other.query(Document).filter_by(id=1).update(change)
                    return write

                with self.assertRaises(document_service.StaleIndex):
                    document_service.publish_index(db, doc, [1], prepare)
                write.assert_not_called()
                current = db.get(Document, 1)
                for field, value in change.items():
                    self.assertEqual(getattr(current, field), value)

    def test_recovery_skips_in_flight_upload_and_releases_guard(self):
        with patch.object(document, "_index_upload") as run:
            def during_upload(*args):
                document.process_indexing_background("demo.txt", 1, 7, "demo.txt", recovery=True)
            run.side_effect = during_upload
            document.process_indexing_background("demo.txt", 1, 7, "demo.txt")
            run.assert_called_once()
            run.side_effect = None
            document.process_indexing_background("demo.txt", 1, 7, "demo.txt", recovery=True)
            self.assertEqual(run.call_count, 2)

    def test_expired_claim_can_be_recovered_but_old_worker_cannot_finish(self):
        from unittest.mock import Mock
        from app.services import document_service, index_jobs

        fixtures.Base.metadata.drop_all(fixtures.TEST_ENGINE)
        fixtures.Base.metadata.create_all(fixtures.TEST_ENGINE)
        sessions = fixtures.TestingSessionLocal
        with sessions() as db:
            db.add(Document(id=1, user_id=1, filename="a.txt", filepath="a.txt",
                            status="processing", vector_collection_id="test"))
            db.commit()
            old = index_jobs.claim(db, 1, 1, "a.txt")
            self.assertFalse(db.in_transaction())
            self.assertTrue(index_jobs.renew(sessions, old))
            self.assertIsNone(index_jobs.claim(db, 1, 1, "a.txt"))
            db.query(Document).update({Document.index_heartbeat:
                                      datetime.now(timezone.utc) - timedelta(hours=1)})
            db.commit()
            new = index_jobs.claim(db, 1, 1, "a.txt")
            self.assertNotEqual(old.index_owner, new.index_owner)
            self.assertFalse(index_jobs.renew(sessions, old))
            index_jobs.release(db, old, failed_pages=0)
            prepare = Mock()
            with self.assertRaises(document_service.StaleIndex):
                document_service.publish_index(db, old, [1], prepare)
            prepare.return_value.assert_not_called()
            published = document_service.publish_index(db, new, [1], prepare)
            self.assertEqual(published.status, "indexed")
            self.assertIsNone(published.index_owner)
            self.assertIsNone(published.index_heartbeat)
