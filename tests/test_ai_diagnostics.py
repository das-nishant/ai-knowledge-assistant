import unittest
from unittest.mock import patch

import test_api as fixtures
from chroma_fixture import temporary_chroma
from langchain_core.embeddings import DeterministicFakeEmbedding

from app.api import diagnostics as api
from app.rag import vectorstore


class DiagnosticsTests(unittest.TestCase):
    def setUp(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        self.client = case.client
        self.headers, user = case._register_and_auth_headers()
        self.uid = user["id"]
        self.enterContext(patch.object(api, "AI_DIAGNOSTIC_USER_IDS", {str(self.uid)}))
        self.enterContext(patch.object(api, "GROQ_API_KEY", "fixture"))
        self.groq = self.enterContext(patch.object(api, "Groq"))
        client = self.groq.return_value.__enter__.return_value
        self.create = client.chat.completions.create
        self.create.return_value.choices[0].message.content = "private provider output"
        self.model = self.enterContext(patch.object(api, "get_embedding_model"))

    def check_ai(self):
        return self.client.post("/diagnostics/ai", headers=self.headers)

    def test_passive_routes_and_denied_requests_do_no_ai_work(self):
        for route in ("/live", "/health"):
            self.assertEqual(self.client.get(route).status_code, 200)
        self.assertEqual(self.client.post("/diagnostics/ai").status_code, 401)
        with patch.object(api, "AI_DIAGNOSTIC_USER_IDS", set()):
            self.assertEqual(self.check_ai().status_code, 403)
        with patch("app.services.usage_service.USER_DAILY_QUERY_LIMIT", 0):
            self.assertEqual(self.check_ai().status_code, 429)
        self.groq.assert_not_called()
        self.model.assert_not_called()

    def test_existing_collection_query_and_quota(self):
        model = DeterministicFakeEmbedding(size=32)
        self.model.return_value = model
        with temporary_chroma() as folder, patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), \
             patch.object(vectorstore, "get_embedding_model", return_value=model):
            vectorstore.create_vectorstore("private.txt", self.uid, 1,
                documents=[fixtures.LCDocument(page_content="private document")])
            result = self.check_ai()
        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.headers["cache-control"], "no-store")
        self.assertEqual(result.json(), {"status": "healthy", "llm": "ok",
                         "embedding_model": "ok", "vector_database": "ok"})
        self.create.assert_called_once()
        self.assertNotIn("private", str(self.create.call_args))
        self.assertEqual(self.client.get("/auth/usage", headers=self.headers).json()["queries_today"], 1)

    def test_failures_are_independent_and_redacted(self):
        self.model.return_value.embed_query.return_value = [float("nan")]
        self.create.side_effect = RuntimeError("secret details")
        with patch.object(api, "_existing_collection") as collection:
            collection.return_value.count.return_value = 1
            result = self.check_ai()
            collection.return_value.query.assert_not_called()
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.json(), {"status": "degraded", "llm": "unavailable",
                         "embedding_model": "unavailable", "vector_database": "readable"})

    def test_no_key_or_store_does_not_create_or_charge(self):
        from pathlib import Path
        self.model.return_value.embed_query.return_value = [1.0]
        with temporary_chroma() as folder, patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), \
             patch.object(api, "GROQ_API_KEY", None):
            result = self.check_ai()
            self.assertFalse((Path(folder) / "chroma.sqlite3").exists())
        self.groq.assert_not_called()
        self.assertEqual(result.status_code, 503)
        self.assertEqual(result.json()["llm"], "unconfigured")
        self.assertEqual(result.json()["vector_database"], "unavailable")
        self.assertEqual(self.client.get("/auth/usage", headers=self.headers).json()["queries_today"], 0)
