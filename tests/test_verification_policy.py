import unittest
from unittest.mock import patch

import test_api as fixtures
from app.api import deps
from app.models import User


class VerificationPolicy(unittest.TestCase):
    def test_enforce_expensive_actions_without_blocking_account_access(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        client = case.client
        with patch.object(deps, "REQUIRE_VERIFIED_EMAIL", True):
            for path, kwargs in [
                ("/chat", {"json": {"message": "Hello"}}),
                ("/chat/stream", {"json": {"message": "Hello"}}),
                ("/conversations/1/regenerate", {}),
                ("/conversations/1/regenerate/stream", {}),
                ("/documents/1/reindex", {}),
                ("/documents/1/summary", {}),
                ("/documents/from-url", {"json": {"url": "https://example.org"}}),
                ("/documents/upload", {"files": {"file": ("a.txt", b"hello")}}),
            ]:
                with self.subTest(path=path):
                    response = client.post(path, headers=headers, **kwargs)
                    self.assertEqual(response.status_code, 403)
                    self.assertIn("Settings", response.json()["detail"])
            self.assertEqual(client.get("/auth/me", headers=headers).status_code, 200)
            self.assertEqual(client.get("/documents", headers=headers).status_code, 200)
            with fixtures.TestingSessionLocal() as db:
                db.get(User, user["id"]).is_verified = True
                db.commit()
            self.assertEqual(client.post("/documents/1/summary", headers=headers).status_code, 404)
