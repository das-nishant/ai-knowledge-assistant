import unittest
from unittest.mock import patch

from fastapi import HTTPException
from langchain_core.embeddings import DeterministicFakeEmbedding

import test_api
from chroma_fixture import temporary_chroma
from scripts.check_rag import seed, vectorstore


class TopicSummaries(unittest.TestCase):
    def test_topic_cannot_enable_unfiltered_overview(self):
        classify = test_api.chat_service._is_overview_query
        for question in ("Executive summary of the report on Saturn", "Summarize executive compensation",
                         "Summarize the population of Saturn", "Overview of lunar geology",
                         "What are the key takeaways about Saturn on page 1?", "Summary of 東京"):
            self.assertFalse(classify(question), question)
        for question in ("Summarize the entire report", "Give me an executive summary",
                         "Prepare a one-page summary of this paper", "Summarize", "Give me a brief overview of this PDF.",
                         "Summarize the core topics in my uploaded documents.",
                         "What are the key takeaways from page 1?", "Explain concepts mentioned in the PDF.",
                         "Summarize pages 2 through 5"):
            self.assertTrue(classify(question), question)

    def test_real_retrieval_rejects_unrelated_summary_and_keeps_supported_questions(self):
        service = test_api.chat_service
        with temporary_chroma() as folder, patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), \
             patch.object(vectorstore, "get_embedding_model", return_value=DeterministicFakeEmbedding(size=32)), \
             patch.object(service, "get_chain") as chain:
            seed()
            question = "Summarize the population of Saturn"
            for planned in ([question], ["Summarize the document"]):
                with patch.object(service, "plan_search_queries", return_value=planned), \
                     self.assertRaises(HTTPException) as error:
                    service._run_rag_pipeline(question, [], 1, 1)
                self.assertEqual(error.exception.status_code, 422)
            chain.assert_not_called()
            _, _, sources = service._prepare_rag_context("Summarize the orchard project code", [], 1, 1)
            self.assertIn("LIME-734", sources[0]["content"])
            for overview in ("Summarize this PDF", "Summarize the entire report",
                             "Give me an executive summary"):
                with self.subTest(overview=overview):
                    _, _, sources = service._prepare_rag_context(overview, [], 1, 1)
                    self.assertEqual({s["page"] for s in sources}, {1, 2})
