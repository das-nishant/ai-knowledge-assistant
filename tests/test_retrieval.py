import unittest
from unittest.mock import patch
from fastapi import HTTPException
from test_api import chat_service, retriever, LCDocument


class RetrievalTests(unittest.TestCase):
    def test_retry_citations_match_reduced_context(self):
        docs = [LCDocument(page_content="x" * 970, metadata={"page": i}) for i in range(1, 6)]
        with patch.object(chat_service, "retrieve_documents", return_value=docs), \
             patch.object(chat_service, "get_chain") as chain:
            chain.return_value.invoke.side_effect = [RuntimeError("413"), "ok"]
            _, sources = chat_service._run_rag_pipeline("Define attention", [], 1)
            context = chain.return_value.invoke.call_args.args[0]["context"]
            self.assertLessEqual(len(context), 2000)
            self.assertEqual([s["page"] for s in sources], [1, 2])
            self.assertNotIn("Page: 3", context)

    def test_retrieval_outage_is_distinct_from_empty_results(self):
        with patch.object(retriever, "get_retriever") as factory, \
             patch.object(retriever, "_keyword_exact_search", return_value=[]):
            factory.return_value.invoke.return_value = []
            self.assertEqual(retriever.retrieve_documents("query"), [])
            factory.side_effect = RuntimeError("unavailable")
            with self.assertRaises(HTTPException) as error:
                retriever.retrieve_documents("query")
            self.assertEqual(error.exception.status_code, 503)
