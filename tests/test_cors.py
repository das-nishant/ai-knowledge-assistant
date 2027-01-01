import runpy
import unittest
from pathlib import Path
from unittest.mock import patch

import test_api  # Configure isolated database and storage before importing the app.
from fastapi.testclient import TestClient

from app.core import config
from app.core.cors import email_frontend_url


def client_for(environment, origins):
    with patch.object(config, "ENVIRONMENT", environment), patch.object(config, "ALLOWED_ORIGINS", origins):
        module = runpy.run_path(str(Path(test_api.main_app.__file__)))
    return TestClient(module["app"])


def preflight(client, origin):
    return client.options("/auth/login", headers={
        "Origin": origin, "Access-Control-Request-Method": "POST",
        "Access-Control-Request-Headers": "authorization,content-type",
    })


class CorsTests(unittest.TestCase):
    def test_email_links_use_a_trusted_frontend(self):
        origins = ["https://App.example:443/", "https://other.example:8443"]
        for value in (None, "", "  "):
            self.assertEqual(email_frontend_url("production", origins, value), "https://app.example")
        self.assertEqual(email_frontend_url("production", origins, origins[1] + "/"), origins[1])
        for value in ("http://localhost:5173", "https://127.0.0.1", "https://unlisted.example",
                      "https://private@app.example", "https://app.example?next=abc"):
            with self.subTest(value=value), self.assertRaisesRegex(RuntimeError, "FRONTEND_URL"):
                email_frontend_url("production", origins, value)
        self.assertEqual(email_frontend_url("development", [], None), "http://localhost:5173")

    def test_invalid_production_policy_stops_startup(self):
        for origin in ("*", "null", "http://example.org", "https://*.example.org",
                       "https://localhost:5173", "https://127.0.0.1", "https://[::1]",
                       "https://example.org/path", "https://example.org?x", "https://example.org#",
                       "https://private@example.org", "https://example.org:99999",
                       "https://example.org:", "https://bad host.example", "https://"):
            with self.subTest(origin=origin), self.assertRaisesRegex(RuntimeError, "ALLOWED_ORIGINS") as exc:
                client_for("production", ["https://good.example", origin])
            self.assertNotIn("private@", str(exc.exception))
        with self.assertRaisesRegex(RuntimeError, "ALLOWED_ORIGINS"):
            client_for("production", [])

    def test_exact_browser_origins_and_ports(self):
        client = client_for("production", ["https://App.Example:443/", "https://other.example:8443"])
        for origin in ("https://app.example", "https://other.example:8443"):
            response = preflight(client, origin)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["access-control-allow-origin"], origin)
            self.assertEqual(client.get("/", headers={"Origin": origin}).headers["access-control-allow-origin"], origin)
        for origin in ("https://sub.app.example", "https://app.example:8443", "https://other.example",
                       "http://localhost:5173", "null"):
            response = preflight(client, origin)
            self.assertEqual(response.status_code, 400)
            self.assertNotIn("access-control-allow-origin", response.headers)
            self.assertNotIn("access-control-allow-origin", client.get("/", headers={"Origin": origin}).headers)

    def test_development_keeps_local_ports(self):
        client = client_for("development", ["http://localhost:5173"])
        self.assertEqual(preflight(client, "http://127.0.0.1:5198").status_code, 200)
