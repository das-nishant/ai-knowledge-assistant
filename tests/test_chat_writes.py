import unittest
from unittest.mock import patch
import test_api as fixtures


class ChatWrites(unittest.TestCase):
    def test_generation_failures_preserve_history(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        hits = fixtures.seed_indexed_document(user["id"])
        client = case.client
        service = fixtures.chat_service
        with patch.object(service, "retrieve_documents", return_value=hits), \
             patch.object(service, "generate_title", return_value="Example"), \
             patch.object(service, "get_chain") as chain:
            chain.return_value.invoke.side_effect = [
                RuntimeError("offline"), "original", RuntimeError("413"), RuntimeError("offline")
            ]
            prompt = {"message": "Define attention"}
            self.assertEqual(client.post("/chat", json=prompt, headers=headers).status_code, 503)
            self.assertEqual(client.get("/conversations", headers=headers).json(), [])
            reply = client.post("/chat", json=prompt, headers=headers).json()
            url = f"/conversations/{reply['conversation_id']}"
            before = client.get(url, headers=headers).json()["messages"]
            self.assertEqual(before[-1]["content"], "original")
            self.assertEqual(client.post(url + "/regenerate", json={}, headers=headers).status_code, 503)
            self.assertEqual(client.get(url, headers=headers).json()["messages"], before)

            with patch.object(service, "_run_rag_pipeline", return_value=("new", before[-1]["sources"])), \
                 patch.object(service, "save_message", side_effect=RuntimeError("write failed")):
                with self.assertRaises(RuntimeError):
                    client.post(url + "/regenerate", json={}, headers=headers)
            self.assertEqual(client.get(url, headers=headers).json()["messages"], before)
