import json
import unittest
from unittest.mock import patch

from app.core.events import logger
import test_api


class EventTests(unittest.TestCase):
    def test_request_correlation_without_sensitive_payloads(self):
        case = test_api.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, _ = case._register_and_auth_headers()
        service = test_api.chat_service
        with self.assertLogs(logger, "INFO") as captured, \
             patch.object(service, "retrieve_documents", return_value=[]), \
             patch.object(service, "get_chain", side_effect=RuntimeError("private-provider-detail")):
            result = case.client.post("/chat?q=private-query", headers=headers,
                                      json={"message": "private-prompt"})
            other = case.client.get("/live")
        self.assertEqual(result.status_code, 503)
        self.assertNotEqual(result.headers["x-request-id"], other.headers["x-request-id"])
        events = [json.loads(record.getMessage()) for record in captured.records]
        related = [entry for entry in events if entry["request_id"] == result.headers["x-request-id"]]
        self.assertEqual([e["event"] for e in related], ["generation_failed", "http_request"])
        self.assertEqual(related[-1]["route"], "/chat")
        self.assertEqual(related[-1]["status"], 503)
        self.assertNotIn("private-", str(events))
        self.assertNotIn(headers["Authorization"], str(events))
