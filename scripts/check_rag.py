"""Evaluate synthetic answers, evidence and inline citations. Live calls are opt-in."""
from contextlib import ExitStack
import json
import os
import re
import tempfile
from time import perf_counter
from unittest.mock import patch

from fastapi import HTTPException
import chromadb
from langchain_core.documents import Document
from app.core.config import GROQ_API_KEY
from app.rag import vectorstore

REFUSAL = "Based on the uploaded documents, this specific information is not mentioned."
FACTS = {
    (1, 1): "LIME-734", (1, 2): "BAY-128", (2, 1): "PEAR-905",
    (3, 1): "OTHER-821",  # Another account, never valid evidence.
}
CASES = [
    ("first", "What is the orchard project code?", 1, [(1, 1)]),
    ("second", "What is the orchard project code?", 2, [(2, 1)]),
    ("page", "Give the storage code on page 2.", 1, [(1, 2)]),
    ("both", "List the two orchard project codes from page 1 of both documents.", None, [(1, 1), (2, 1)]),
    ("unrelated", "What is the population of Saturn?", 1, []),
]


def seed():
    for doc, owner in [(1, 1), (2, 1), (3, 2)]:
        pages = [
            Document(page_content=f"The orchard project code is {FACTS[doc, 1]}.", metadata={"page": 0})
        ]
        if doc == 1:
            pages.append(Document(page_content="The storage code is BAY-128.", metadata={"page": 1}))
        vectorstore.create_vectorstore("example.pdf", owner, doc, documents=pages)


def grounded_answer(answer, required):
    """Accept only the seeded code claims and their citations in this closed fixture."""
    remaining = {FACTS[key] for key in required}
    page = required[0][1]  # Both orchard documents share the same page number.
    subject = "storage" if page == 2 else "orchard project"
    citation = rf"\[(?:example\.pdf,\s*)?page\s+{page}\]"
    claim = re.compile(
        rf"(?:(?:the\s+)?{subject}\s+codes?\s+(?:is|are)\s+)?"
        rf"([A-Z]+-\d+)\b[.\s]*(?:{citation})?", re.I,
    )
    text = answer.replace("**", "").strip()
    while remaining:
        match = claim.match(text)
        if not match or match[1].upper() not in remaining:
            return False
        remaining.remove(match[1].upper())
        text = text[match.end():].strip()
        if remaining:
            text = re.sub(r"^[.,;]?\s*(?:and\s+)?", "", text, flags=re.I)
    return text in ("", ".")


def evaluate(ask):
    results = {}
    for name, question, scope, required in CASES:
        started = perf_counter()
        try:
            answer, sources = ask(question, [], 1, scope)
        except HTTPException as exc:
            if exc.status_code != 422 or not str(exc.detail).startswith("No supporting passages"):
                raise
            answer, sources = REFUSAL, []
        keys = {(s.get("document_id"), s.get("page")) for s in sources}
        allowed = {key for key in FACTS if key[0] != 3 and scope in (None, key[0])}
        pages = {int(p) for p in re.findall(r"\[(?:[^\[\]]+?,\s*)?Page\s+(\d+)\]", answer, re.I)}
        support = all(any(
            s.get("document_id") == doc and s.get("page") == page
            and FACTS[doc, page] in s.get("content", "") for s in sources
        ) for doc, page in required)
        results[name] = {
            "answer": grounded_answer(answer, required) and support if required else answer.strip() == REFUSAL,
            "evidence": keys <= allowed and support and all(s.get("filename") == "example.pdf" for s in sources),
            "inline_pages": pages == {page for _, page in required},
            "elapsed_ms": round((perf_counter() - started) * 1000),
        }
    metrics = {key: sum(case[key] for case in results.values()) / len(results)
               for key in ("answer", "evidence", "inline_pages")}
    return {"cases": results, "scores": metrics}


def main():
    if not GROQ_API_KEY:
        raise SystemExit("Configure GROQ_API_KEY before running the live check.")
    os.environ["DATABASE_URL"] = "sqlite://"
    from app.services.chat_service import _run_rag_pipeline

    factory = chromadb.PersistentClient
    with tempfile.TemporaryDirectory() as folder, ExitStack() as clients:
        def open_client(*args, **kwargs):
            return clients.enter_context(factory(*args, **kwargs))

        with patch.object(vectorstore, "CHROMA_PERSIST_DIR", folder), patch.object(chromadb, "PersistentClient", open_client):
            seed()
            report = evaluate(_run_rag_pipeline)
    print(json.dumps(report, indent=2))
    if min(report["scores"].values()) < 1:
        raise SystemExit("One or more synthetic grounding checks failed.")


if __name__ == "__main__":
    main()
