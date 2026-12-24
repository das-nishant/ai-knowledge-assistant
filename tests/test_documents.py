import unittest
from unittest.mock import patch
from pathlib import Path
import test_api as fixtures
from app.rag import vectorstore


class LifecycleTests(unittest.TestCase):
    def test_failed_cleanup_can_be_retried(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, _ = case._register_and_auth_headers()
        with patch.object(fixtures.document_api, "load_pdf", return_value=[]), \
             patch("app.api.document.upload_collection_id", return_value="test"), \
             patch.object(fixtures.document_api, "prepare_index"):
            doc = case.client.post("/documents/upload", headers=headers,
                files={"file": ("notes.pdf", b"%PDF-1.4 test", "application/pdf")}).json()
        with fixtures.TestingSessionLocal() as db:
            path = Path(fixtures.document_api.get_document_by_id(db, doc["id"]).filepath)
        url = f"/documents/{doc['id']}"
        with patch.object(fixtures.document_api, "delete_document_vectors", side_effect=[False, True]):
            self.assertEqual(case.client.delete(url, headers=headers).status_code, 503)
            self.assertTrue(path.exists())
            docs = case.client.get("/documents", headers=headers).json()
            self.assertEqual(docs[0]["status"], "deleting")
            for action in ("summary", "reindex"):
                self.assertEqual(case.client.post(url + "/" + action, headers=headers).status_code, 409)
            prompt = {"message": "Explain", "document_id": doc["id"]}
            with patch.object(fixtures.chat_service, "generate_title", return_value="Example"):
                self.assertEqual(case.client.post("/chat", json=prompt, headers=headers).status_code, 409)
            path.unlink()  # Simulate interruption after file cleanup.
            self.assertEqual(case.client.delete(url, headers=headers).status_code, 200)
            self.assertFalse(path.exists())

    def test_failed_write_only_removes_new_chunks(self):
        with patch.object(vectorstore, "get_vectorstore") as factory:
            store = factory.return_value
            store.get.return_value = {"ids": ["old"]}
            store._collection.upsert.side_effect = RuntimeError("failed")
            with self.assertRaises(RuntimeError):
                vectorstore.create_vectorstore("test.pdf", document_id=1,
                    documents=[fixtures.LCDocument(page_content="hello")])
            ids = store._collection.upsert.call_args.kwargs["ids"]
            self.assertNotIn("old", ids)
            store.delete.assert_called_once_with(ids=ids)
