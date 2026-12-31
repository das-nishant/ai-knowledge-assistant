import asyncio
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_api as fixtures
from app.api import document


class UploadTests(unittest.TestCase):
    def test_locked_rejected_uploads_are_retried(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, _ = case._register_and_auth_headers()
        with (
            TemporaryDirectory() as folder,
            patch.object(document, "UPLOAD_DIR", folder),
            patch.object(document, "upload_collection_id", return_value="test"),
            patch.object(document, "fetch_url_document", return_value=("demo.txt", "demo")),
            patch.object(document, "create_document", side_effect=RuntimeError("insert failed")),
        ):
            with patch.object(Path, "unlink", side_effect=PermissionError("locked")):
                for route, kwargs in (
                    ("upload", {"files": {"file": ("notes.txt", b"demo", "text/plain")}}),
                    ("from-url", {"json": {"url": "https://example.org"}}),
                ):
                    result = case.client.post("/documents/" + route, headers=headers, **kwargs)
                    self.assertEqual(result.status_code, 503)
                document.retry_upload_cleanup()
            self.assertEqual(len(list(Path(folder).rglob("*.unconfirmed"))), 2)
            document.retry_upload_cleanup()
            self.assertFalse(any(p.is_file() for p in Path(folder).rglob("*")))

    def test_both_ingestion_routes_run_quota_checks_outside_event_loop(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, _ = case._register_and_auth_headers()
        check = document.enforce_document_quota

        def worker_check(*args):
            with self.assertRaises(RuntimeError):
                asyncio.get_running_loop()
            return check(*args)

        with (
            TemporaryDirectory() as folder,
            patch.object(document, "UPLOAD_DIR", folder),
            patch.object(document, "upload_collection_id", return_value="test"),
            patch.object(document, "process_indexing_background") as index,
            patch.object(document, "fetch_url_document", return_value=("article.txt", "demo")),
            patch.object(document, "enforce_document_quota", side_effect=worker_check) as quota,
            patch.object(document, "CHUNK_READ_SIZE", 2),
        ):
            for endpoint, data in (
                ("upload", {"files": {"file": ("notes.txt", b"demo", "text/plain")}}),
                ("from-url", {"json": {"url": "https://example.org"}}),
            ):
                with self.subTest(endpoint=endpoint):
                    quota.reset_mock()
                    result = case.client.post(f"/documents/{endpoint}", headers=headers, **data)
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(result.json()["file_size"], 4)
                    self.assertEqual(quota.call_count, 2)  # preflight and locked recheck
            self.assertEqual(index.call_count, 2)
            self.assertEqual([f.read_bytes() for f in Path(folder).rglob("*.txt")], [b"demo"] * 2)

    def test_database_insert_error_removes_only_current_upload(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, _ = case._register_and_auth_headers()
        with TemporaryDirectory() as folder, patch.object(document, "UPLOAD_DIR", folder), \
             patch.object(document, "upload_collection_id", return_value="test"), \
             patch.object(document, "process_indexing_background") as index:
            def upload():
                return case.client.post("/documents/upload", headers=headers,
                    files={"file": ("a" * 250 + ".pdf", b"%PDF-1.4 example", "application/pdf")})
            result = upload()
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()["filename"], "a" * 250 + ".pdf")
            original = list(Path(folder).rglob("*.pdf"))
            self.assertEqual(len(original), 1)
            with patch.object(document, "create_document", side_effect=RuntimeError("write failed")):
                self.assertEqual(upload().status_code, 503)
            self.assertEqual(list(Path(folder).rglob("*.pdf")), original)
            index.assert_called_once()

    def test_over_quota_skips_network_and_remove_rejected_file(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, _ = case._register_and_auth_headers()
        with patch("app.services.usage_service.USER_DOCUMENT_LIMIT", 0), patch.object(document, "fetch_url_document") as fetch:
            result = case.client.post("/documents/from-url", json={"url": "https://example.org"}, headers=headers)
            self.assertEqual(result.status_code, 403)
            fetch.assert_not_called()
        with TemporaryDirectory() as folder, patch.object(document, "UPLOAD_DIR", folder), \
             patch.object(document, "upload_collection_id", return_value="test"), \
             patch("app.services.usage_service.USER_STORAGE_LIMIT_BYTES", 2):
            result = case.client.post("/documents/upload", headers=headers,
                                      files={"file": ("notes.txt", b"abc", "text/plain")})
            self.assertEqual(result.status_code, 413)
            self.assertEqual(list(Path(folder).rglob("*.txt")), [])

    def test_commit_failure_reconciles_upload_and_url(self):
        from contextlib import nullcontext
        from sqlalchemy.exc import OperationalError

        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, _ = case._register_and_auth_headers()
        session = fixtures.TestingSessionLocal.class_
        commit = session.commit

        def fail(db):
            if persisted:
                commit(db)
            raise OperationalError("COMMIT", {}, Exception("disconnected"))

        for persisted in (False, True):
            for source in ("upload", "from-url"):
                with self.subTest(source=source, persisted=persisted), TemporaryDirectory() as folder, \
                     patch.object(document, "UPLOAD_DIR", folder), \
                     patch.object(document, "upload_collection_id", return_value="test"), \
                     patch.object(document, "fetch_url_document", return_value=("demo.txt", "abc")), \
                     patch.object(session, "commit", fail):
                    data = ({"files": {"file": ("demo.txt", b"abc", "text/plain")}}
                            if source == "upload" else {"json": {"url": "https://example.org"}})
                    outage = (patch.object(document, "SessionLocal", side_effect=RuntimeError)
                              if source == "from-url" else nullcontext())
                    with outage:
                        response = case.client.post("/documents/" + source, headers=headers, **data)
                    self.assertEqual(response.status_code, 503)
                    if source == "from-url":
                        self.assertEqual(len(list(Path(folder).rglob("*.unconfirmed"))), 1)
                        document.retry_upload_cleanup()
                    self.assertFalse(list(Path(folder).rglob("*.unconfirmed")))
                    self.assertEqual(len(list(Path(folder).rglob("*.txt"))), int(persisted))
