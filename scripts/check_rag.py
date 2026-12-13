"""Opt-in live smoke test. Only synthetic text is indexed and sent to Groq."""
import os
import tempfile
from unittest.mock import patch

from langchain_core.documents import Document
from app.core.config import GROQ_API_KEY
from app.rag import vectorstore


def main():
    if not GROQ_API_KEY:
        raise SystemExit("Configure GROQ_API_KEY before running the live check.")
    # Isolate the database binding used by the chat service imports.
    os.environ["DATABASE_URL"] = "sqlite://"
    from app.services.chat_service import _run_rag_pipeline

    with tempfile.TemporaryDirectory() as folder, \
         patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder):
        page = Document(page_content="The orchard project code is LIME-734.", metadata={"page": 0})
        vectorstore.create_vectorstore("example.pdf", 1, 1, documents=[page])
        answer, sources = _run_rag_pipeline("What is the orchard project code?", [], 1, 1)
        if "LIME-734" not in answer or not any(
            source["page"] == 1 and source["filename"] == "example.pdf" for source in sources
        ):
            raise SystemExit("Expected the project code and a page 1 source.")
    print("Live embedding, retrieval, generation and source check passed.")


if __name__ == "__main__":
    main()
