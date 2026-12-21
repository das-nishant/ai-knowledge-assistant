import unittest
from unittest.mock import patch
import test_api as fixtures
from app.models.document import Document


class DocumentScope(unittest.TestCase):
    def test_only_owned_indexed_sources_reach_generation(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        _, other = case._register_and_auth_headers(email="other@example.com")
        with fixtures.TestingSessionLocal() as db:
            for i, status in enumerate(["indexed", "processing", "failed", "deleting", "indexed"], 1):
                db.add(Document(id=i, filename=f"{i}.pdf", filepath=str(i), status=status,
                                user_id=(other if i == 5 else user)["id"]))
            db.commit()
        service = fixtures.chat_service
        hits = [fixtures.LCDocument(page_content=f"item{i}", metadata={
            "user_id": user["id"], "document_id": i, "page": 1,
        }) for i in range(1, 7)]
        with patch.object(service, "retrieve_documents", return_value=hits) as search, \
             patch.object(service, "_fetch_page_docs", return_value=hits[::-1]), \
             patch.object(service, "get_chain") as chain, \
             patch.object(service, "generate_title", return_value="Title"):
            for i, expected in [(2, 409), (3, 409), (4, 409), (5, 404), (6, 404)]:
                result = case.client.post("/chat", headers=headers,
                    json={"message": "Explain", "document_id": i})
                self.assertEqual(result.status_code, expected)
            search.assert_not_called()
            chain.assert_not_called()
            chain.return_value.invoke.return_value = "Answer"
            result = case.client.post("/chat", headers=headers, json={"message": "Explain page 1"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual([s["content"] for s in result.json()["sources"]], ["item1"])
            self.assertEqual(chain.return_value.invoke.call_args.args[0]["context"].count("item"), 1)

    def test_folder_must_have_indexed_documents_before_ai_work(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        _, other = case._register_and_auth_headers(email="other@example.com")
        with fixtures.TestingSessionLocal() as db:
            for owner, status in [(user, "processing"), (other, "indexed")]:
                db.add(Document(user_id=owner["id"], folder="Notes", status=status,
                                filename="notes.md", filepath="notes.md"))
            db.commit()
        with patch.object(fixtures.chat_service, "plan_search_queries") as plan:
            for route in ("/chat", "/chat/stream"):
                for args, code in [
                    ({"folder": "Notes"}, 409),
                    ({"folder": "  "}, 400),
                    ({"folder": "Notes", "document_id": 1}, 400),
                ]:
                    result = case.client.post(route, headers=headers, json={"message": "Summarize", **args})
                    self.assertEqual(result.status_code, code)
            plan.assert_not_called()

    def test_empty_library_never_spends_quota_or_calls_model(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, owner = case._register_and_auth_headers()
        _, other = case._register_and_auth_headers(email="another@example.com")
        fixtures.seed_indexed_document(other["id"])
        with fixtures.TestingSessionLocal() as db:
            db.add(Document(user_id=owner["id"], filename="waiting.pdf", filepath="waiting", status="processing"))
            db.commit()
        with patch.object(fixtures.chat_service, "plan_search_queries") as plan, \
             patch.object(fixtures.chat_service, "get_chain") as chain:
            for route in ("/chat", "/chat/stream"):
                result = case.client.post(route, headers=headers, json={"message": "Hello"})
                self.assertEqual(result.status_code, 409)
                self.assertIn("indexing", result.json()["detail"])
            plan.assert_not_called()
            chain.assert_not_called()
        self.assertEqual(case.client.get("/auth/usage", headers=headers).json()["queries_today"], 0)
        self.assertEqual(case.client.get("/conversations", headers=headers).json(), [])

    def test_no_usable_passages_stop_chat_and_preserve_existing_answers(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        hits = fixtures.seed_indexed_document(user["id"])
        service = fixtures.chat_service
        prompt = {"message": "Find the code"}
        with patch.object(service, "retrieve_documents", return_value=hits) as search, \
             patch.object(service, "plan_search_queries", return_value=["code"]), \
             patch.object(service, "get_chain") as chain, \
             patch.object(service, "generate_title", return_value="Title") as title:
            chain.return_value.invoke.return_value = "Original"
            result = case.client.post("/chat", headers=headers, json=prompt)
            url = f"/conversations/{result.json()['conversation_id']}"
            before = case.client.get(url, headers=headers).json()["messages"]
            chain.reset_mock()
            title.reset_mock()
            for matches in ([], [fixtures.LCDocument(page_content=" ", metadata=hits[0].metadata)],
                            [fixtures.LCDocument(page_content="stale", metadata={
                                **hits[0].metadata, "index_key": "old",
                            })]):
                search.return_value = matches
                for suffix in ("", "/stream"):
                    for route, body in (("/chat", prompt), (url + "/regenerate", {})):
                        result = case.client.post(route + suffix, headers=headers, json=body)
                        self.assertEqual(result.status_code, 422, result.text)
                        self.assertIn("No supporting passages", result.json()["detail"])
            chain.assert_not_called()
            title.assert_not_called()
            self.assertEqual(case.client.get(url, headers=headers).json()["messages"], before)
            self.assertEqual(len(case.client.get("/conversations", headers=headers).json()), 1)
