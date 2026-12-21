import json
import unittest
from unittest.mock import Mock, patch

from fastapi import HTTPException
from test_api import LCDocument, chat_service as service


class PageRetryTests(unittest.TestCase):
    def test_compact_json_and_stream_keep_all_requested_pages(self):
        pages = [1, 2, 3, 4]
        docs = [LCDocument(page_content=f"Page {p} of book.pdf: fact-{p} " + "x" * 970,
                           metadata={"page": p, "filename": "book.pdf", "document_id": 1})
                for p in pages]
        question = "Summarize pages 1-4"
        with patch.object(service, "retrieve_documents", return_value=docs), \
             patch.object(service, "_fetch_page_docs", return_value=docs), \
             patch.object(service, "get_chain") as chain:
            chain.return_value.invoke.side_effect = [RuntimeError("413"), "answer"]
            _, sources = service._run_rag_pipeline(question, [], 1)
            self.assertEqual([s["page"] for s in sources], pages)
            chain.return_value.stream.side_effect = [RuntimeError("429"), iter(["answer"])]
            done = Mock(return_value={})
            events = list(service._stream_rag_events(question, [], docs, "initial", [], 1, done))
            self.assertEqual(json.loads(events[-1][6:])["type"], "done")
            done.assert_called_once_with("answer", sources)
            for method in (chain.return_value.invoke, chain.return_value.stream):
                prompt = method.call_args.args[0]["context"]
                self.assertLessEqual(len(prompt), 2000)
                for source in sources:
                    self.assertTrue(source["content"].startswith(f"fact-{source['page']}"))
                    self.assertIn(source["content"], prompt)

    def test_impossible_budget_does_not_send_partial_evidence(self):
        docs = [LCDocument(page_content="evidence", metadata={"page": p}) for p in (1, 2)]
        with self.assertRaises(HTTPException) as caught:
            service._build_context(docs, 32, [1, 2])
        self.assertEqual(caught.exception.status_code, 422)
