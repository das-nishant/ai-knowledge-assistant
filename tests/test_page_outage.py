import unittest
from unittest.mock import patch

import test_api as fixtures


class PageOutageTests(unittest.TestCase):
    def test_outage_and_missing_page_have_distinct_responses_before_generation(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        hits = fixtures.seed_indexed_document(user["id"])
        hits[0].metadata["page"] = 1
        service = fixtures.chat_service
        with patch.object(service, "retrieve_documents", return_value=hits), \
             patch.object(service, "get_vectorstore") as store, \
             patch.object(service, "get_chain") as chain:
            for route in ("/chat", "/chat/stream"):
                for outage, expected in [(True, 503), (False, 422)]:
                    store.side_effect = ConnectionError("private detail") if outage else None
                    store.return_value.similarity_search.return_value = []
                    response = case.client.post(route, headers=headers, json={"message": "Explain page 2"})
                    self.assertEqual(response.status_code, expected, response.text)
                    self.assertIn("unavailable" if outage else "page(s) 2", response.json()["detail"])
                    self.assertNotIn("private detail", response.text)
            chain.assert_not_called()
            self.assertEqual(case.client.get("/conversations", headers=headers).json(), [])

    def test_optional_sampling_can_fall_back_to_semantic_hits(self):
        service = fixtures.chat_service
        doc = fixtures.LCDocument(page_content="Evidence", metadata={"page": 1})
        with patch.object(service, "retrieve_documents", return_value=[doc]), \
             patch.object(service, "get_vectorstore", side_effect=ConnectionError()):
            _, _, sources = service._prepare_rag_context("Summarize the document", [], 1)
            self.assertEqual(sources[0]["content"], "Evidence")
