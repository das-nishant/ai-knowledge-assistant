import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse
import zipfile
from pathlib import Path
import tempfile

import test_api  # noqa: F401 - Configures isolated SQLite test DB
from fastapi.testclient import TestClient

from app.core.database import Base
from app.main import app
from app.rag.loader import load_document
from app.rag.web_loader import (
    _extract_json_object_after,
    _get_with_safe_redirects,
    _validate_public_url,
    extract_webpage_text,
)


class NewFeaturesTests(unittest.TestCase):
    def test_conversation_restores_last_successful_scope(self):
        headers = self._auth_headers()
        hits = test_api.seed_indexed_document(self.client.get("/auth/me", headers=headers).json()["id"])
        doc_id = hits[0].metadata["document_id"]
        with test_api.TestingSessionLocal() as db:
            db.get(test_api.document_api.Document, doc_id).folder = "Notes"
            db.commit()
        with patch("app.services.chat_service.retrieve_documents", return_value=hits), \
             patch("app.services.chat_service.plan_search_queries", return_value=["neurons"]), \
             patch("app.services.chat_service.get_chain") as chain, \
             patch("app.services.chat_service.generate_title", return_value="Neurons"):
            chain.return_value.invoke.return_value = "Answer"
            chain.return_value.stream.side_effect = lambda *_: iter(["Updated"])
            result = self.client.post("/chat", headers=headers,
                                      json={"message": "Explain neurons", "document_id": doc_id})
            followup = {"conversation_id": result.json()["conversation_id"], "message": "Explain further"}
            path = "/conversations/" + str(followup["conversation_id"])

            def check(document, folder):
                detail = self.client.get(path, headers=headers).json()
                self.assertEqual((detail["scope_document_id"], detail["scope_folder"]), (document, folder))

            check(doc_id, None)
            self.assertEqual(self.client.post("/chat", headers=headers, json=followup).status_code, 200)
            check(doc_id, None)
            self.assertEqual(self.client.post(path + "/regenerate", headers=headers).status_code, 200)
            check(doc_id, None)
            self.client.post(path + "/regenerate", headers=headers, json={"folder": "Missing"})
            check(doc_id, None)
            self.client.post(path + "/regenerate/stream", headers=headers, json={"folder": "Notes"})
            check(None, "Notes")
            self.client.post(path + "/regenerate/stream", headers=headers, json={})
            check(None, "Notes")
            stream = self.client.post("/chat/stream", headers=headers, json=followup)
            self.assertIn('"type": "done"', stream.text)
            check(None, "Notes")
            self.client.post("/chat", headers=headers, json={**followup, "document_id": doc_id})
            check(doc_id, None)
            self.client.post("/chat/stream", headers=headers, json={**followup, "document_id": None})
            check(None, None)
            self.client.post(path + "/regenerate", headers=headers, json={"folder": None})
            check(None, None)

    def setUp(self):
        Base.metadata.drop_all(bind=test_api.TEST_ENGINE)
        Base.metadata.create_all(bind=test_api.TEST_ENGINE)
        self.client = TestClient(app)

    def _auth_headers(self, email: str = "tester@example.com"):
        res = self.client.post(
            "/auth/register",
            json={"name": "Tester", "email": email, "password": "orchard sparrow blue trail"},
        )
        self.assertEqual(res.status_code, 200, res.text)
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    def test_lost_quota_race_blocks_query_planning(self):
        from fastapi import HTTPException

        headers = self._auth_headers()
        test_api.seed_indexed_document(self.client.get("/auth/me", headers=headers).json()["id"])
        with (
            patch("app.services.chat_service.reserve_generation", side_effect=HTTPException(429)),
            patch("app.services.chat_service.plan_search_queries") as plan,
        ):
            for path in ("/chat", "/chat/stream"):
                response = self.client.post(path, headers=headers, json={"message": "Compare A and B"})
                self.assertEqual(response.status_code, 429, response.text)
            plan.assert_not_called()

    def test_streaming_chat_and_regenerate_share_and_search(self):
        headers = self._auth_headers()
        hits = test_api.seed_indexed_document(self.client.get("/auth/me", headers=headers).json()["id"])
        fake_chain = MagicMock()
        fake_chain.stream.side_effect = [
            iter(["Hello ", "world!"]),
            iter(["Updated ", "reply!"]),
        ]

        with patch("app.services.chat_service.retrieve_documents", return_value=hits), \
             patch("app.services.chat_service.plan_search_queries", return_value=["neurons"]), \
             patch("app.services.chat_service.get_chain", return_value=fake_chain), \
             patch("app.services.chat_service.generate_title", return_value="Neural Networks"):
            r1 = self.client.post("/chat/stream", json={"message": "Explain neurons"}, headers=headers)
            self.assertEqual(r1.status_code, 200)
            ev1 = [json.loads(line[6:]) for line in r1.text.split("\n\n") if line.startswith("data: ")]
            self.assertEqual([e["type"] for e in ev1], ["token", "token", "done"])
            conv_id = ev1[-1]["conversation_id"]

            r2 = self.client.post(f"/conversations/{conv_id}/regenerate/stream", json={}, headers=headers)
            self.assertEqual(r2.status_code, 200)
            ev2 = [json.loads(line[6:]) for line in r2.text.split("\n\n") if line.startswith("data: ")]
            self.assertEqual("".join(e["content"] for e in ev2 if e["type"] == "token"), "Updated reply!")

        from app.models import Message
        with test_api.TestingSessionLocal() as db:
            answer = db.query(Message).filter_by(conversation_id=conv_id, role="assistant").one()
            answer.sources = [{"document_id": 7, "filename": "notes.txt", "page": 1, "content": "Private passage"}]
            db.commit()
        private = self.client.get(f"/conversations/{conv_id}", headers=headers)
        self.assertIn("Private passage", private.text)

        # Share & revoke
        share = self.client.post(f"/conversations/{conv_id}/share", headers=headers)
        self.assertEqual(share.status_code, 200)
        token = share.json()["share_token"]

        public_res = self.client.get(f"/shared/{token}")
        self.assertEqual(public_res.status_code, 200)
        self.assertEqual(len(public_res.json()["messages"]), 2)
        self.assertEqual(public_res.headers["cache-control"], "no-store")
        self.assertEqual(public_res.json()["messages"][-1]["sources"], [{"filename": "notes.txt", "page": 1}])
        self.assertNotIn("Private passage", public_res.text)

        self.assertEqual(self.client.delete(f"/conversations/{conv_id}/share", headers=headers).status_code, 200)
        self.assertEqual(self.client.get(f"/shared/{token}").status_code, 404)

        # Global search + user isolation
        search_res = self.client.get("/search", params={"q": "Updated"}, headers=headers)
        self.assertEqual(search_res.status_code, 200)
        self.assertEqual(len(search_res.json()["messages"]), 1)

        other_headers = self._auth_headers("other@example.com")
        other_search = self.client.get("/search", params={"q": "Updated"}, headers=other_headers)
        self.assertEqual(other_search.status_code, 200)
        self.assertEqual(len(other_search.json()["messages"]), 0)

        # Usage tracking
        usage = self.client.get("/auth/usage", headers=headers)
        self.assertEqual(usage.status_code, 200)
        self.assertEqual(usage.json()["queries_today"], 2)
        self.assertEqual(self.client.delete("/conversations", headers=headers).status_code, 200)
        self.assertEqual(self.client.get("/auth/usage", headers=headers).json()["queries_today"], 2)
        with patch("app.services.usage_service.USER_DAILY_QUERY_LIMIT", 2):
            for path in ("/chat", "/chat/stream"):
                self.assertEqual(self.client.post(path, headers=headers, json={"message": "Hello"}).status_code, 429)

    def test_private_reset_response(self):
        self._auth_headers()
        def request(email):
            result = self.client.post("/auth/forgot-password", json={"email": email})
            self.assertEqual(result.status_code, 200)
            return result.json()

        with patch.dict("os.environ", SHOW_DEV_EMAIL_LINKS="0"), patch("app.api.auth.smtp_configured", return_value=False):
            expected = request("missing@example.com")
            self.assertEqual(request("tester@example.com"), expected)
        with patch.dict("os.environ", SHOW_DEV_EMAIL_LINKS="1"), patch("app.api.auth.ENVIRONMENT", "production"), \
             patch("app.api.auth.smtp_configured", return_value=True), patch("app.api.auth.send_email", side_effect=OSError) as send:
            self.assertEqual(request("tester@example.com"), expected)
            send.assert_called_once()

    @patch.dict("os.environ", SHOW_DEV_EMAIL_LINKS="1")
    @patch("app.api.auth.smtp_configured", new=lambda: False)
    def test_forgot_reset_password_and_email_verification(self):
        headers = self._auth_headers("verify@example.com")

        # Email verification
        verify_req = self.client.post("/auth/resend-verification", headers=headers)
        self.assertEqual(verify_req.status_code, 200)
        vtoken = parse_qs(urlparse(verify_req.json()["dev_verify_url"]).query)["token"][0]
        verified = self.client.post("/auth/verify-email", json={"token": vtoken})
        self.assertEqual(verified.status_code, 200)
        self.assertTrue(verified.json()["is_verified"])

        # Forgot & reset password
        forgot = self.client.post("/auth/forgot-password", json={"email": "verify@example.com"})
        self.assertEqual(forgot.status_code, 200)
        rtoken = parse_qs(urlparse(forgot.json()["dev_reset_url"]).query)["token"][0]

        # Reset token cannot access authenticated routes
        self.assertEqual(self.client.get("/auth/me", headers={"Authorization": f"Bearer {rtoken}"}).status_code, 401)

        reset = self.client.post("/auth/reset-password", json={"token": rtoken, "new_password": "indigo sail walnut bridge"})
        self.assertEqual(reset.status_code, 200)

        # Single-use token check
        reuse = self.client.post("/auth/reset-password", json={"token": rtoken, "new_password": "another test field moon"})
        self.assertEqual(reuse.status_code, 400)

        login = self.client.post("/auth/login", json={"email": "verify@example.com", "password": "indigo sail walnut bridge"})
        self.assertEqual(login.status_code, 200)

    def test_multi_format_folders_and_web_loader(self):
        headers = self._auth_headers("docs@example.com")

        with patch("app.api.document.load_document", return_value=[]), \
             patch("app.api.document.upload_collection_id", return_value="col1"), \
             patch("app.api.document.prepare_index"):
            up = self.client.post(
                "/documents/upload",
                files={"file": ("notes.md", b"# Heading\n\nBody text.", "text/markdown")},
                data={"folder": "Study"},
                headers=headers,
            )
            self.assertEqual(up.status_code, 200)
            doc_id = up.json()["id"]
            self.assertEqual(up.json()["folder"], "Study")

        moved = self.client.patch(f"/documents/{doc_id}/folder", json={"folder": "Biology"}, headers=headers)
        self.assertEqual(moved.status_code, 200)
        self.assertEqual(moved.json()["folder"], "Biology")

        folders = self.client.get("/documents/folders", headers=headers)
        self.assertEqual(folders.status_code, 200)
        self.assertEqual(folders.json(), ["Biology"])

        # Loader checks (.docx & .txt) + web extractor
        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp) / "test.docx"
            xml = (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>DOCX test content</w:t></w:r></w:p></w:body></w:document>"
            )
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/document.xml", xml)
            docs = load_document(str(docx_path))
            self.assertEqual(len(docs), 1)
            self.assertIn("DOCX test content", docs[0].page_content)

        fname, page_text = extract_webpage_text(
            "<html><head><title>Test</title></head><body><p>Hello Web</p></body></html>",
            "https://example.com/page",
        )
        self.assertEqual(fname, "Test.txt")
        self.assertIn("Hello Web", page_text)

        yt = _extract_json_object_after(
            'var ytInitialPlayerResponse = {"videoDetails":{"shortDescription":"a }; b"}};',
            r"ytInitialPlayerResponse\s*=\s*\{",
        )
        self.assertEqual(yt["videoDetails"]["shortDescription"], "a }; b")

        with self.assertRaises(ValueError):
            _validate_public_url("http://127.0.0.1:8000/admin")

        # Verify SSRF redirect targets are also validated and blocked
        fake_redirect = MagicMock()
        fake_redirect.is_redirect = True
        fake_redirect.headers = {"location": "http://127.0.0.1:8000/internal"}
        fake_client = MagicMock()
        fake_redirect.is_success = False
        fake_client.stream.return_value.__enter__.return_value = fake_redirect
        with self.assertRaises(ValueError):
            _get_with_safe_redirects(fake_client, "https://example.com/start")

    def test_extraction_and_summary_sampling_quality(self):
        from app.rag.loader import _split_into_sections, extract_summary_sample, load_document
        from app.rag.web_loader import _format_transcript_paragraphs, extract_webpage_text

        # DOCX extracts tables row-by-row without smashing columns together
        with tempfile.TemporaryDirectory() as tmp:
            docx_path = Path(tmp) / "table.docx"
            xml = (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body>"
                "<w:p><w:r><w:t>Heading</w:t></w:r></w:p>"
                "<w:tbl><w:tr>"
                "<w:tc><w:p><w:r><w:t>Metric</w:t></w:r></w:p></w:tc>"
                "<w:tc><w:p><w:r><w:t>98%</w:t></w:r></w:p></w:tc>"
                "</w:tr></w:tbl>"
                "</w:body></w:document>"
            )
            with zipfile.ZipFile(docx_path, "w") as zf:
                zf.writestr("word/document.xml", xml)
            docs = load_document(str(docx_path))
            self.assertIn("Metric | 98%", docs[0].page_content)

            # Long single-newline text does not split mid-word across sections
            txt_path = Path(tmp) / "long.txt"
            long_text = "\n".join(f"Sentence number {i} contains important details." for i in range(180))
            txt_path.write_text(long_text, encoding="utf-8")
            sections = _split_into_sections(long_text, max_chars=400)
            self.assertTrue(len(sections) > 2)
            for sec in sections:
                self.assertLessEqual(len(sec), 400)
                self.assertFalse(sec.endswith("import"))

            # Summary sampling keeps full text when under max_chars without slicing unevenly
            md_path = Path(tmp) / "notes.md"
            p1 = "Intro paragraph " * 150  # ~2400 chars
            p2 = "Second section"
            md_path.write_text(f"{p1}\n\n{'x' * 700}\n\n{p2}", encoding="utf-8")
            sample, total = extract_summary_sample(str(md_path), max_pages=5, max_chars=12000)
            self.assertGreaterEqual(total, 1)
            self.assertIn(p2, sample)

        # Webpage parser prioritizes <main>/<article> and extracts meta description & tables
        html = (
            "<html><head><title>Article Title</title>"
            '<meta name="description" content="Concise page summary.">'
            "</head><body>"
            "<div class='banner'>Cookie notice popup</div>"
            "<main><article><h1>Main Heading</h1>"
            "<p>" + ("Substantial article body content. " * 12) + "</p>"
            "<table><tr><td>Alpha</td><td>Beta</td></tr></table>"
            "</article></main></body></html>"
        )
        _, extracted = extract_webpage_text(html, "https://example.com/article")
        self.assertIn("Description: Concise page summary.", extracted)
        self.assertIn("Main Heading", extracted)
        self.assertIn("Alpha | Beta", extracted)
        self.assertNotIn("Cookie notice popup", extracted)

        # YouTube caption fragments merge into readable paragraphs
        formatted = _format_transcript_paragraphs(["Hello world.", "Next point.", "Third point."])
        self.assertEqual(formatted, "Hello world. Next point. Third point.")

    def test_full_section_summary_coverage(self):
        from app.rag.loader import extract_summary_batches, extract_summary_sample

        with tempfile.TemporaryDirectory() as tmp:
            doc_path = Path(tmp) / "lecture.txt"
            sections = [f"Section {i} unique_marker_{i} " + ("detail " * 260) for i in range(1, 22)]
            doc_path.write_text("\n\n".join(sections), encoding="utf-8")

            sample, total_pages = extract_summary_sample(str(doc_path), max_pages=24, max_chars=16000)
            self.assertEqual(total_pages, 21)
            for i in range(1, 22):
                self.assertIn(f"[Page {i} of 21]", sample)

            batches, batch_total = extract_summary_batches(str(doc_path), batch_chars=9500, max_batches=6)
            self.assertGreater(len(batches), 1)
            self.assertEqual(batch_total, 21)
