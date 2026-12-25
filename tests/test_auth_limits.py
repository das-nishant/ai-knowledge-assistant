import unittest
from unittest.mock import patch

import test_api as fixtures
from app.models.auth_limit import AuthLimit
from app.services import auth_limits


class AuthLimitTests(unittest.TestCase):
    def setUp(self):
        self.case = fixtures.ApiIntegrationTests()
        self.case.setUpClass()
        self.case.setUp()
        self.post = self.case.client.post

    def test_login_counts_failed_requests_and_expires_without_extending(self):
        def login(email):
            return self.post("/auth/login", json={"email": email, "password": "invalid"})

        with patch.dict(auth_limits.LIMITS, login=(10, 1)), patch.object(
            auth_limits, "time", return_value=1000
        ) as clock, patch.object(auth_limits, "WINDOW", 60):
            self.assertEqual(login("alice@example.com").status_code, 401)
            clock.return_value = 1010
            blocked = login("ALICE@example.com")
            self.assertEqual(blocked.status_code, 429)
            self.assertEqual(blocked.headers["Retry-After"], "50")
            self.assertEqual(login("bob@example.com").status_code, 401)
            clock.return_value = 1060
            self.assertEqual(login("alice@example.com").status_code, 401)
            auth_limits.prune_expired()
            with fixtures.TestingSessionLocal() as db:
                self.assertEqual(db.query(AuthLimit).count(), 3)
            clock.return_value = 1121
            auth_limits.prune_expired()
            with fixtures.TestingSessionLocal() as db:
                self.assertEqual(db.query(AuthLimit).count(), 0)

    def test_ip_limit_applies_across_emails_and_is_route_specific(self):
        with patch.dict(auth_limits.LIMITS, register=(1, 5)):
            self.case._register_and_auth_headers()
            data = {"email": "other@example.com", "name": "Other", "password": "orchard sparrow blue trail"}
            with patch("app.api.auth.hash_password") as hashed:
                result = self.post("/auth/register", json=data, headers={"X-Forwarded-For": "192.0.2.1"})
                self.assertEqual(result.status_code, 429)
                hashed.assert_not_called()
            self.assertEqual(self.post("/auth/login", json=data).status_code, 401)

    def test_email_limits_prevent_delivery_and_keep_reset_responses_private(self):
        headers, user = self.case._register_and_auth_headers()
        with patch.dict(auth_limits.LIMITS, forgot=(10, 1), resend=(10, 1)), \
             patch("app.api.auth.smtp_configured", return_value=True), patch("app.api.auth.send_email") as send:
            for status in (200, 429):
                responses = [self.post("/auth/forgot-password", json={"email": email})
                             for email in (user["email"], "missing@example.com")]
                self.assertEqual([r.status_code for r in responses], [status, status])
                self.assertEqual(responses[0].json(), responses[1].json())
                self.assertEqual(self.post("/auth/resend-verification", headers=headers).status_code, status)
            self.assertEqual(send.call_count, 2)
