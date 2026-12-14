import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from chroma_fixture import temporary_chroma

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
                    db.add(Document(id=i+1, user_id=1, vector_collection_id="test", filename=path.name, filepath=str(path),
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

    def test_missing_or_wrong_collection_preserves_retry_record(self):
        from app.rag import vectorstore
        fixtures.Base.metadata.drop_all(fixtures.TEST_ENGINE)
        fixtures.Base.metadata.create_all(fixtures.TEST_ENGINE)
        with temporary_chroma() as folder:
            root = Path(folder)
            path = root / "example.pdf"
            path.touch()
            original = vectorstore.Chroma(persist_directory=str(root / "original"))._collection
            original.add(ids=["chunk"], embeddings=[[1., 2.]], metadatas=[
                {"document_id": 42, "user_id": 1, "source": str(path)}
            ])
            other = vectorstore.Chroma(persist_directory=str(root / "other"))._collection
            other.add(ids=["other"], embeddings=[[1., 2.]], metadatas=[{"document_id": 42}])
            with fixtures.TestingSessionLocal() as db:
                db.add(Document(id=42, user_id=1, filename=path.name, filepath=str(path),
                                status="deleting", vector_collection_id=str(original.id)))
                db.commit()
            for mount in ("missing", "other"):
                with patch.object(vectorstore, "CHROMA_PERSIST_DIR", str(root / mount)):
                    document.retry_pending_deletions()
                with fixtures.TestingSessionLocal() as db:
                    self.assertEqual(db.get(Document, 42).status, "deleting")
                self.assertTrue(path.exists())
                self.assertEqual(original.count(), 1)
                self.assertEqual(other.count(), 1)
            self.assertFalse((root / "missing").exists())
            with patch.object(vectorstore, "CHROMA_PERSIST_DIR", str(root / "original")):
                document.retry_pending_deletions()
            self.assertEqual(original.count(), 0)
            self.assertFalse(path.exists())

    def test_unverified_legacy_document_keeps_retry_record(self):
        from app.rag import vectorstore
        fixtures.Base.metadata.drop_all(fixtures.TEST_ENGINE)
        fixtures.Base.metadata.create_all(fixtures.TEST_ENGINE)
        with temporary_chroma() as folder, patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder):
            path = Path(folder) / "legacy.pdf"
            path.touch()
            collection = vectorstore.Chroma(persist_directory=folder)._collection
            with fixtures.TestingSessionLocal() as db:
                db.add(Document(id=1, user_id=1, filename=path.name, filepath=str(path), status="deleting"))
                db.commit()
            document.retry_pending_deletions()
            self.assertTrue(path.exists())
            collection.add(ids=["original"], embeddings=[[1., 2.]], metadatas=[
                {"document_id": 1, "user_id": 1, "source": str(path)}
            ])
            document.retry_pending_deletions()
            self.assertFalse(path.exists())
            self.assertEqual(collection.count(), 0)
