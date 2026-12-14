"""Opt-in Groq evaluation with synthetic data in an isolated Chroma store."""
import os
import tempfile
from unittest.mock import patch

from langchain_core.documents import Document
from app.core.config import GROQ_API_KEY
from app.rag import vectorstore


def evaluate(ask):
    # Both documents deliberately have the same display name.
    for doc_id, expected, excluded in [(1, "LIME-734", "PEAR-905"), (2, "PEAR-905", "LIME-734")]:
        answer, sources = ask("What is the orchard project code?", [], 1, doc_id)
        if expected not in answer or excluded in answer:
            raise ValueError(f"Incorrect or mixed answer for document {doc_id}")
        if not sources or any(
            source.get("document_id") != doc_id or source.get("page") != 1
            or source.get("filename") != "example.pdf" for source in sources
        ):
            raise ValueError(f"Incorrect sources for document {doc_id}")

    answer, _ = ask("What is the population of Saturn?", [], 1, 1)
    refusal = "Based on the uploaded documents, this specific information is not mentioned."
    if answer.strip() != refusal:
        raise ValueError("Expected the specified response for unrelated questions")


def main():
    if not GROQ_API_KEY:
        raise SystemExit("Configure GROQ_API_KEY before running the live check.")
    os.environ["DATABASE_URL"] = "sqlite://"
    from app.services.chat_service import _run_rag_pipeline

    with tempfile.TemporaryDirectory() as folder, patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder):
        for doc_id, code in enumerate(["LIME-734", "PEAR-905"], start=1):
            page = Document(page_content=f"The orchard project code is {code}.", metadata={"page": 0})
            vectorstore.create_vectorstore("example.pdf", 1, doc_id, documents=[page])
        evaluate(_run_rag_pipeline)
    print("Both scoped answers, sources and unrelated question passed.")


if __name__ == "__main__":
    main()
