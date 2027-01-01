import unittest
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import patch

import test_api as fixtures


class SummaryErrors(unittest.TestCase):
    def test_only_sampled_pages_are_accepted(self):
        from app.rag.loader import _sample_pages
        sample, total = _sample_pages(9, lambda _: "Text\n\n[Page 4 of 9]\nBody", 2, 500)
        valid = fixtures.document_api._valid_summary_pages
        self.assertTrue(valid("Fact [Page 1] [Page 9]", sample, total))
        self.assertTrue(valid("## 📌 Executive Summary\nDr. Lee reported 2.5%. [Page 1]\n"
                              "## 📊 Extracted Key Details & Facts\n- First [Page 1]. Second [Page 9].",
                              sample, total))
        for text in ("[Page 1]", "- [Page 1]", "1. [Page 1]", "Uncited. Fact [Page 1]",
                     "Fact [Page 1]. Uncited", "- Uncited\n- Fact [Page 1]",
                     "## Uncited claim\nFact [Page 1]", "Fact [Page 1]\n[Page 9]"):
            with self.subTest(text=text):
                self.assertFalse(valid(text, sample, total))
        for summary in ("[Page 1] [Page 4]", "[Page 10]", "[Page 1] [Pages 2-3]", "No citation"):
            self.assertFalse(valid(summary, sample, total))

    def test_summary_reports_final_provider_result(self):
        case = fixtures.ApiIntegrationTests()
        case.setUpClass()
        case.setUp()
        headers, user = case._register_and_auth_headers()
        api = fixtures.document_api
        path = Path(fixtures._TMP_DIR.name) / "summary.txt"
        path.write_text("A short sample.")
        with fixtures.TestingSessionLocal.begin() as db:
            db.add(api.Document(id=1, filename=path.name, filepath=str(path),
                                user_id=user["id"], status="indexed"))

        empty = SimpleNamespace(content="  ")
        limited = RuntimeError("private details")
        limited.status_code = 429
        offline = RuntimeError("private details")
        cases = [
            ([SimpleNamespace(content="Uncited. Other [Page 1]"), SimpleNamespace(content="[Page 1]")],
             502, "citations"),
            ([empty, empty], 502, "empty summary"),
            ([limited, offline], 503, "unavailable"),
            ([empty, limited], 429, "rate limit"),
            ([limited, empty], 502, "empty summary"),
            ([RuntimeError("413"), RuntimeError("413")], 502, "size limit"),
            ([ValueError("private details")], 503, "unavailable"),
            ([empty, SimpleNamespace(content="Recovered [Page 1]")], 200, "Recovered"),
            ([SimpleNamespace(content="Missing"), SimpleNamespace(content="Bad [Page 2]")],
             502, "citations"),
            ([SimpleNamespace(content="Bad [Page 0]"), SimpleNamespace(content="OK [Page 1]")],
             200, "OK [Page 1]"),
            (None, 503, "unavailable"),
        ]
        for responses, code, message in cases:
            with self.subTest(message=message), patch.object(api, "ChatGroq") as provider:
                if responses is None:
                    provider.side_effect = ValueError("private details")
                else:
                    provider.return_value.invoke.side_effect = responses
                result = case.client.post("/documents/1/summary", headers=headers)
                self.assertEqual(result.status_code, code, result.text)
                self.assertIn(message, result.text)
                self.assertNotIn("private details", result.text)
                self.assertEqual(provider.return_value.invoke.call_count, len(responses or []))
        self.assertEqual(case.client.get("/auth/usage", headers=headers).json()["queries_today"], len(cases))
