import json
import logging
import traceback
import unittest
from unittest.mock import patch

from app.core.events import logger
import test_api


class EventTests(unittest.TestCase):
    def test_raw_server_access_logs_are_suppressed(self):
        with self.assertNoLogs("uvicorn.access", "INFO"):
            logging.getLogger("uvicorn.access").info(
                '%s - "%s %s HTTP/%s" %d', "127.0.0.1", "GET",
                "/private-path?token=private-token", "1.1", 200,
            )

    def test_server_exception_keeps_type_without_private_details(self):
        server = logging.getLogger("uvicorn.error")
        with self.assertLogs(server, "INFO") as captured:
            server.info("Application startup complete")
            try:
                raise ValueError("private-provider-message")
            except ValueError as exc:
                server.error("Exception in ASGI application", exc_info=exc)
        output = " ".join(captured.output)
        self.assertIn("Application startup complete", output)
        self.assertIn("ValueError", output)
        self.assertNotIn("private-", output)

    def test_startup_error_does_not_print_database_details(self):
        with patch.object(test_api.main_app, "migrate", side_effect=ValueError("private-sql")):
            try:
                test_api.main_app._init_database()
            except RuntimeError:
                output = traceback.format_exc()
            else:
                self.fail("Migration failure should stop startup")
        self.assertIn("Database initialization failed (ValueError)", output)
        self.assertNotIn("private-sql", output)

    def test_request_correlation_without_sensitive_payloads(self):
        case = test_api.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        hits = test_api.seed_indexed_document(user["id"])
        service = test_api.chat_service
        with self.assertLogs(logger, "INFO") as captured, \
             patch.object(service, "retrieve_documents", return_value=hits), \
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

    def test_unhandled_error_keeps_request_id_after_middleware_unwinds(self):
        from fastapi.testclient import TestClient
        from app.api import auth

        client = TestClient(test_api.main_app.app, raise_server_exceptions=False)
        with self.assertLogs(logger, "INFO") as captured, patch.object(
            auth, "get_user_by_email", side_effect=RuntimeError("private-detail")
        ):
            response = client.post("/auth/login", headers={"Origin": "http://localhost:5173"}, json={
                "email": "example@example.com", "password": "private-password",
            })
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.headers["access-control-allow-origin"], "http://localhost:5173")
        self.assertIn("X-Request-ID", response.headers["access-control-expose-headers"])
        identifier = response.headers["x-request-id"]
        self.assertTrue(identifier)
        events = [json.loads(record.getMessage()) for record in captured.records]
        self.assertEqual([event["event"] for event in events], ["unhandled_exception", "http_request"])
        self.assertEqual(events[-1]["status"], 500)
        self.assertEqual({event["request_id"] for event in events}, {identifier})
        self.assertNotIn("private-", response.text + str(events))
