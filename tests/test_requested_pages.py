import unittest
from unittest.mock import patch

from fastapi import HTTPException
from langchain_core.embeddings import DeterministicFakeEmbedding

import test_api
from chroma_fixture import temporary_chroma
from scripts.check_rag import seed, vectorstore


class RequestedPages(unittest.TestCase):
    def test_only_requested_pages_can_reach_generation(self):
        service = test_api.chat_service
        with temporary_chroma() as folder, patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), \
             patch.object(vectorstore, "get_embedding_model", return_value=DeterministicFakeEmbedding(size=32)), \
             patch.object(service, "get_chain") as chain:
            seed()
            for question in ("Explain page 99", "What is the orchard project code on page 99?",
                             "What is the orchard project code on page #99?",
                             "What is the orchard project code on pg. 99?",
                             "Summarize pages 1 and 99"):
                with self.assertRaises(HTTPException) as error:
                    service._run_rag_pipeline(question, [], 1, 1)
                self.assertEqual(error.exception.status_code, 422)
                self.assertIn("99", error.exception.detail)
            chain.assert_not_called()
            chain.return_value.invoke.return_value = "BAY-128 [Page 2]"
            _, sources = service._run_rag_pipeline("Explain page 2", [], 1, 1)
            self.assertEqual([source["page"] for source in sources], [2])
            self.assertNotIn("LIME-734", chain.return_value.invoke.call_args.args[0]["context"])
            _, _, overview = service._prepare_rag_context("Summarize the document", [], 1, 1)
            self.assertEqual({s["page"] for s in overview}, {1, 2})

    def test_lists_and_ranges(self):
        extract = test_api.chat_service.extract_target_pages
        self.assertEqual(extract("Pages 2, 4 and 6–8"), [2, 4, 6, 7, 8])
        for notation in ("page #2", "Pg. 2", "page no. 2", "p#2", "PG 2"):
            self.assertEqual(extract(notation), [2])
            self.assertTrue(test_api.chat_service._is_overview_query("Summarize " + notation))
        self.assertEqual(extract("pp. #2–#4, #6 and #8"), [2, 3, 4, 6, 8])
        self.assertEqual(extract("Explain p53 and issue #99"), [])
        for question in ("page 0", "pages 5-2"):
            with self.assertRaises(HTTPException):
                extract(question)
