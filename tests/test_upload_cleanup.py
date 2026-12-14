import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import test_api as fixtures
from app.api import document


class UploadTests(unittest.TestCase):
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
