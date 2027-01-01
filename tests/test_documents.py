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

    def prepare_batches(self, store, retired):
        store._client.get_max_batch_size.return_value = 2
        store.get.return_value = {"ids": ["old"]}
        store.embeddings.embed_documents.side_effect = lambda texts: [[1.0] for _ in texts]
        pages = [fixtures.LCDocument(page_content=str(i)) for i in range(5)]
        return vectorstore.prepare_index("test.pdf", document_id=1, documents=pages,
                                         retire_after_commit=retired)

    def test_batches_prepared_before_publication_and_retired_after_all_writes(self):
        with patch.object(vectorstore, "get_vectorstore") as factory:
            store = factory.return_value
            retired = []
            write = self.prepare_batches(store, retired)
            calls = store.embeddings.embed_documents.call_args_list
            self.assertEqual([len(c.args[0]) for c in calls], [2, 2, 1])
            store._collection.upsert.assert_not_called()
            self.assertEqual(retired, [])
            write()
            writes = store._collection.upsert.call_args_list
            self.assertEqual([c.kwargs["documents"] for c in writes], [c.args[0] for c in calls])
            self.assertEqual(retired, ["old"])
            store.delete.assert_not_called()

    def test_failed_write_only_removes_new_chunks(self):
        with patch.object(vectorstore, "get_vectorstore") as factory:
            store = factory.return_value
            retired = []
            write = self.prepare_batches(store, retired)
            store._collection.upsert.side_effect = [None, RuntimeError("failed")]
            with self.assertRaisesRegex(RuntimeError, "failed"):
                write()
            ids = [c.kwargs["ids"] for c in store._collection.upsert.call_args_list]
            self.assertEqual([len(batch) for batch in ids], [2, 2])
            self.assertTrue(all("old" not in batch for batch in ids))
            self.assertEqual([c.kwargs["ids"] for c in store.delete.call_args_list], ids)
            self.assertEqual(retired, [])
