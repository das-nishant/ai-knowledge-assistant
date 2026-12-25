import unittest

import test_api as fixtures
from app.core.security import hash_password
from app.models.user import User
from app.schemas.user import ChangePasswordRequest, ResetPasswordRequest, UserRegister
from pydantic import ValidationError


class PasswordPolicyTests(unittest.TestCase):
    def test_policy_is_shared_across_new_password_fields(self):
        for model, field, extra in (
            (UserRegister, "password", {"email": "test@example.com", "name": "Test"}),
            (ResetPasswordRequest, "new_password", {"token": "fixture-token"}),
            (ChangePasswordRequest, "new_password", {"current_password": "legacy"}),
        ):
            for invalid in ("oak blue night", " " * 16, "x" * 30, "123456789012345",
                            "Password123456!", "  too short       ", "ab" * 64 + "c"):
                with self.assertRaises(ValidationError):
                    model(**extra, **{field: invalid})
            for valid in ("oak blue night🌙", "A" * 127 + "B", "  green river sunrise  "):
                data = model(**extra, **{field: valid})
                self.assertEqual(getattr(data, field), valid)

    def test_legacy_login_and_change(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        email = "legacy@example.com"
        with fixtures.TestingSessionLocal.begin() as db:
            db.add(User(name="Legacy", email=email, hashed_password=hash_password("legacy")))
        client = case.client
        login = client.post("/auth/login", json={"email": email, "password": "legacy"})
        self.assertEqual(login.status_code, 200)
        headers = {"Authorization": "Bearer " + login.json()["access_token"]}
        for password, status in (("short!", 422), ("orchard lantern sunrise", 200)):
            response = client.put("/auth/change-password", headers=headers, json={
                "current_password": "legacy", "new_password": password,
            })
            self.assertEqual(response.status_code, status)
            self.assertNotIn(password, response.text)
