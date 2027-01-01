import os
from pathlib import Path
import runpy
import secrets
import unittest
from unittest.mock import patch

from dotenv import dotenv_values


ROOT = Path(__file__).resolve().parents[1]


class SigningSecretTests(unittest.TestCase):
    def load(self, **settings):
        settings.setdefault("ALLOWED_ORIGINS", "https://app.example.org")
        with patch.dict(os.environ, settings, clear=True), patch("dotenv.load_dotenv"):
            return runpy.run_path(str(ROOT / "app/core/config.py"))["SECRET_KEY"]

    def test_production_rejects_unsafe_values_without_echoing_them(self):
        example = dotenv_values(ROOT / ".env.example")["SECRET_KEY"]
        for key in ("", " " * 50, "x" * 64, example, "dev-only-insecure-secret-key-change-me",
                    "test-secret-key-for-unit-tests-only", secrets.token_hex(15) + "x", " " + example.upper()):
            with self.assertRaisesRegex(RuntimeError, "SECRET_KEY") as caught:
                self.load(ENVIRONMENT=" Production ", SECRET_KEY=key)
            if key.strip():
                self.assertNotIn(key.strip(), str(caught.exception))

    def test_production_alias_and_precedence(self):
        key = secrets.token_hex(32)
        for settings in ({}, {"JWT_SECRET_KEY": "too-short"},
                         {"SECRET_KEY": "too-short", "JWT_SECRET_KEY": key}):
            with self.assertRaises(RuntimeError):
                self.load(ENVIRONMENT="production", **settings)
        self.assertEqual(self.load(ENVIRONMENT="production", JWT_SECRET_KEY=key), key)
        boundary = secrets.token_hex(16)
        self.assertEqual(self.load(ENVIRONMENT="production", SECRET_KEY=boundary,
                                   JWT_SECRET_KEY=key), boundary)

    def test_development_fallback_still_warns(self):
        with patch("warnings.warn") as warn:
            self.assertEqual(self.load(), "dev-only-insecure-secret-key-change-me")
        warn.assert_called_once()
        self.assertIs(warn.call_args.args[1], RuntimeWarning)
