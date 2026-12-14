"""Exercise the installed Chroma backend without model downloads or network calls."""
import unittest
from unittest.mock import patch

from chroma_fixture import temporary_chroma

from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding

from app.rag import vectorstore
from app.rag.retriever import retrieve_documents


class ChromaIntegration(unittest.TestCase):
    def test_document_and_user_filters_and_cleanup(self):
        embeddings = DeterministicFakeEmbedding(size=32)
        with temporary_chroma() as folder, \
             patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), \
             patch.object(vectorstore, "get_embedding_model", return_value=embeddings):
            for user, doc_id in [(1, 10), (1, 11), (2, 12)]:
                page = Document(page_content=f"Orchard reference {doc_id}", metadata={"page": 0})
                store = vectorstore.create_vectorstore("same.pdf", user, doc_id, documents=[page])

            def ids(user, doc_id=None):
                hits = retrieve_documents("Orchard", user_id=user, document_id=doc_id)
                return {hit.metadata["document_id"] for hit in hits}

            self.assertEqual(ids(1), {10, 11})
            self.assertEqual(ids(1, 10), {10})
            self.assertEqual(ids(2, 10), set())
            self.assertTrue(vectorstore.delete_document_vectors(10, str(store._collection.id)))
            self.assertEqual(ids(1), {11})
            self.assertEqual(ids(2), {12})

    def test_staged_replacement_preserves_legacy_and_active_versions(self):
        from app.rag.retriever import build_metadata_filter
        with temporary_chroma() as folder, patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), patch.object(
            vectorstore, "get_embedding_model", return_value=DeterministicFakeEmbedding(size=32)
        ):
            for doc_id, key in [(11, None), (12, "active"), (12, "staged")]:
                retired = []
                store = vectorstore.create_vectorstore(
                    "test.pdf", user_id=42, document_id=doc_id, index_key=key,
                    documents=[Document(page_content="example", metadata={"page": 0})],
                    retire_after_commit=retired,
                )
            where = build_metadata_filter(42, [11, "active"], page=1)
            self.assertEqual(len(store.get(where=where)["ids"]), 2)
            self.assertEqual(len(retired), 1)
            self.assertTrue(vectorstore.delete_document_vectors(12, str(store._collection.id)))
            self.assertEqual(len(store.get(where=where)["ids"]), 1)
