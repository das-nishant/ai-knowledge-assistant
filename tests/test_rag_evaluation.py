from unittest import TestCase
from unittest.mock import Mock, patch

from langchain_core.embeddings import DeterministicFakeEmbedding
import test_api
from chroma_fixture import temporary_chroma
from scripts.check_rag import REFUSAL, evaluate, seed, vectorstore


class EvaluationTests(TestCase):
    def test_real_retrieval_with_scripted_answers(self):
        service = test_api.chat_service
        with temporary_chroma() as folder, patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), \
             patch.object(vectorstore, "get_embedding_model", return_value=DeterministicFakeEmbedding(size=32)), \
             patch.object(service, "get_chain") as chain:
            seed()
            chain.return_value.invoke.side_effect = [
                "LIME-734 [Page 1]", "PEAR-905 [Page 1]", "BAY-128 [example.pdf, Page 2]",
                "LIME-734 and PEAR-905 [Page 1]",
            ]
            report = evaluate(service._run_rag_pipeline)
            self.assertEqual(chain.return_value.invoke.call_count, 4)
        self.assertEqual(set(report["scores"].values()), {1}, report)

    def test_catches_wrong_pages_claims_and_out_of_scope_evidence(self):
        foreign = {"document_id": 3, "page": 1, "filename": "example.pdf", "content": "OTHER-821"}
        report = evaluate(Mock(return_value=("LIME-734 and OTHER-821 [Page 9]", [foreign])))
        self.assertEqual(set(report["scores"].values()), {0}, report)
