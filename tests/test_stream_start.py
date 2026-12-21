import json
import unittest
from unittest.mock import Mock, patch

import test_api as fixtures


class StreamStartupTests(unittest.TestCase):
    def test_setup_failure_ends_with_one_error_and_no_write(self):
        complete = Mock()
        service = fixtures.chat_service
        with patch.object(service, "get_chain", side_effect=RuntimeError("provider detail")):
            events = list(service._stream_rag_events("hello", [], [], "", [], None, complete))
        self.assertEqual(len(events), 1)
        self.assertTrue(events[0].startswith("data: "))
        self.assertEqual(json.loads(events[0][6:])["type"], "error")
        self.assertNotIn("provider detail", events[0])
        complete.assert_not_called()

    def test_rate_limit_after_token_never_retries_or_saves(self):
        service = fixtures.chat_service
        complete = Mock()
        error = RuntimeError("private")
        error.status_code = 429

        def tokens():
            yield "partial"
            raise error

        with patch.object(service, "get_chain") as chain:
            chain.return_value.stream.return_value = tokens()
            events = list(service._stream_rag_events("hello", [], [], "", [], None, complete))
            chain.return_value.stream.assert_called_once()
        self.assertEqual(json.loads(events[-1][6:])["status"], 429)
        self.assertNotIn("private", events[-1])
        complete.assert_not_called()

    def test_final_failure_matches_json_and_stream(self):
        from fastapi import HTTPException
        service = fixtures.chat_service
        doc = fixtures.LCDocument(page_content="support")
        for last, code in [(RuntimeError("429"), 429), (RuntimeError("413"), 502),
                           (RuntimeError("private id 42993"), 503)]:
            with patch.object(service, "_prepare_rag_context", return_value=([doc], "support", [])), \
                 patch.object(service, "get_chain") as chain:
                chain.return_value.invoke.side_effect = [RuntimeError("413"), last]
                chain.return_value.stream.side_effect = [RuntimeError("413"), last]
                with self.assertRaises(HTTPException) as caught:
                    service._run_rag_pipeline("question", [])
                self.assertEqual(caught.exception.status_code, code)
                events = list(service._stream_rag_events("question", [], [doc], "support", [], None, Mock()))
                self.assertEqual(json.loads(events[0][6:]), {
                    "type": "error", "status": code, "detail": caught.exception.detail,
                })
