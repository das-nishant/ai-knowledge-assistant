"""Hybrid retriever utilities (semantic MMR + exact keyword lookup + RRF reranking)."""
import math
import re
from fastapi import HTTPException
from langchain_core.documents import Document as LCDocument
from app.rag.vectorstore import get_vectorstore

_STOPWORDS = {
    "what", "when", "where", "which", "who", "whom", "whose", "why", "how",
    "about", "above", "after", "again", "against", "all", "also", "and",
    "any", "are", "because", "been", "before", "being", "below", "between",
    "both", "but", "can", "could", "did", "does", "doing", "down", "during",
    "each", "explain", "few", "for", "from", "further", "give", "had", "has",
    "have", "having", "here", "hers", "herself", "him", "himself", "his",
    "into", "its", "itself", "just", "list", "main", "many", "more", "most",
    "much", "must", "only", "other", "our", "ours", "out", "over", "own",
    "page", "pages", "please", "same", "she", "should", "some", "such",
    "summarize", "summary", "tell", "than", "that", "the", "their", "theirs",
    "them", "themselves", "then", "there", "these", "they", "this", "those",
    "through", "under", "until", "very", "was", "were", "what's", "with",
    "would", "your", "yours", "document", "documents", "file", "files", "pdf",
}


def build_metadata_filter(
    user_id: int | None = None,
    document_id: int | list[int | str] | None = None,
    page: int | None = None,
) -> dict:
    conditions = []
    if page is not None:
        conditions.append({"page": int(page)})
    if user_id is not None:
        conditions.append({"user_id": int(user_id)})
    if isinstance(document_id, list):
        # An empty SQL allowlist must never become an unrestricted search.
        legacy = [v for v in document_id if isinstance(v, int)]
        keys = [v for v in document_id if isinstance(v, str)]
        allowed = []
        if legacy:
            allowed.append({"document_id": {"$in": legacy}})
        if keys:
            allowed.append({"index_key": {"$in": keys}})
        if not allowed:
            raise ValueError("Empty document scope")
        conditions.append({"$or": allowed} if len(allowed) > 1 else allowed[0])
    elif document_id is not None:
        conditions.append({"document_id": int(document_id)})

    if len(conditions) > 1:
        return {"$and": conditions}
    if len(conditions) == 1:
        return conditions[0]
    return {}


def get_retriever(
    user_id: int | None = None,
    document_id: int | list[int | str] | None = None,
    top_k: int = 6,
    search_type: str = "mmr",
):
    vectorstore = get_vectorstore()
    filter_dict = build_metadata_filter(user_id=user_id, document_id=document_id)

    search_kwargs: dict = {"k": top_k}
    if search_type == "mmr":
        search_kwargs["fetch_k"] = max(top_k * 3, 18)
        search_kwargs["lambda_mult"] = 0.7

    if filter_dict:
        search_kwargs["filter"] = filter_dict

    return vectorstore.as_retriever(
        search_type=search_type,
        search_kwargs=search_kwargs,
    )


def extract_priority_keywords(query: str, max_terms: int = 3) -> list[str]:
    """Extract high-signal technical terms, acronyms, numbers, or domain words for exact lookup."""
    tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]{1,}", query)
    scored: list[tuple[int, str]] = []
    seen: set[str] = set()

    for raw in tokens:
        clean = raw.strip(".,;:!?()[]{}\"'")
        lowered = clean.lower()
        if len(clean) < 2 or lowered in _STOPWORDS or lowered in seen:
            continue
        seen.add(lowered)

        # Boost acronyms, hyphenated/numeric terms (e.g., ResNet-50, F1-score, GPT-4), and longer words
        score = 0
        if any(c.isupper() for c in clean) and any(c.islower() or c.isdigit() or c == "-" for c in clean):
            score += 4
        elif clean.isupper() and len(clean) >= 2:
            score += 4
        if "-" in clean or any(c.isdigit() for c in clean):
            score += 3
        if len(clean) >= 6:
            score += 2
        else:
            score += 1

        scored.append((score, clean))

    scored.sort(key=lambda item: (-item[0], -len(item[1])))
    return [term for _, term in scored[:max_terms]]


def _keyword_exact_search(
    query: str,
    user_id: int | None = None,
    document_id: int | list[int | str] | None = None,
    limit_per_term: int = 3,
) -> list[LCDocument]:
    """Perform exact substring lookups in ChromaDB for high-signal query terms."""
    keywords = extract_priority_keywords(query)
    if not keywords:
        return []

    try:
        vectorstore = get_vectorstore()
        collection = getattr(vectorstore, "_collection", None)
        if collection is None:
            return []
        where_filter = build_metadata_filter(user_id=user_id, document_id=document_id) or None

        results: list[LCDocument] = []
        seen = set()
        for kw in keywords:
            try:
                res = collection.get(
                    where=where_filter,
                    where_document={"$contains": kw},
                    limit=limit_per_term,
                    include=["documents", "metadatas"],
                )
                docs = res.get("documents") or []
                metas = res.get("metadatas") or []
                for content, meta in zip(docs, metas):
                    key = chunk_key(meta or {}, content)
                    if content and key not in seen:
                        seen.add(key)
                        results.append(LCDocument(page_content=content, metadata=meta or {}))
            except Exception:
                continue
        return results
    except Exception:
        return []


def chunk_key(metadata: dict, content: str) -> tuple:
    return metadata.get("document_id"), metadata.get("filename"), metadata.get("page"), content


def rerank_with_rrf(
    ranked_lists: list[list[LCDocument]],
    query: str,
    top_k: int = 6,
    rrf_k: int = 60,
) -> list[LCDocument]:
    """Fuse multiple retrieval lists using Reciprocal Rank Fusion + lexical term overlap."""
    query_terms = {t.lower() for t in extract_priority_keywords(query, max_terms=6)}
    scores: dict[tuple, float] = {}
    doc_by_key: dict[tuple, LCDocument] = {}

    for doc_list in ranked_lists:
        for rank, doc in enumerate(doc_list):
            key = chunk_key(doc.metadata, doc.page_content)
            doc_by_key.setdefault(key, doc)
            scores[key] = scores.get(key, 0.0) + 1.0 / (rrf_k + rank + 1)

    if query_terms:
        for key, doc in doc_by_key.items():
            lower_content = doc.page_content.lower()
            hits = sum(1 for term in query_terms if term in lower_content)
            if hits:
                scores[key] += 0.005 * hits

    sorted_keys = sorted(scores.keys(), key=lambda k: scores[k], reverse=True)
    return [doc_by_key[k] for k in sorted_keys[:top_k]]


# Keep extraction and topic matching consistent. "p. 5" is a page, "p53" a possible topic.
_PAGE_NUMBER = r"(?:#\s*)?\d+\b"
PAGE_SPAN = rf"{_PAGE_NUMBER}(?:\s*(?:[-–—]|to|through)\s*{_PAGE_NUMBER})?"
PAGE_REFERENCE = re.compile(
    rf"\b(?:pages?|pgs?\.?|pp\.?|p\.|p(?=[\s#]))\s*(?:(?:number|no\.?)\s*)?"
    rf"({PAGE_SPAN}(?:\s*(?:,\s*(?:and\s+)?|and\s+|&)\s*{PAGE_SPAN})*)",
    re.IGNORECASE,
)


# Cosine similarity is independent of Chroma's configured distance metric.
MIN_COSINE = 0.35


def relevant_passages(query: str, docs: list, store) -> list:
    """Accept strong term matches or semantic matches, preserving retrieval order."""
    if not docs:
        return []
    topic = PAGE_REFERENCE.sub("", query)
    terms = {t.casefold() for t in extract_priority_keywords(topic, 12)
             if t.casefold() not in {"is", "of", "in", "on", "do", "to", "it", "an", "at", "as", "be", "by", "or", "me"}}
    if not terms and topic != query:
        return docs  # A page request with no topic asks for the page itself.

    # A requested page already narrows the search. One topic hit there
    # suffices, even when the answer is an identifier without a "code" label.
    required = 1 if topic != query or len(terms) <= 1 else 2

    def exact(doc):
        body = re.sub(r"^Page \d+ of .*?: ", "", doc.page_content, count=1)
        tokens = {w.strip(".-") for w in re.findall(r"[\w.-]+", body.casefold())}
        matches = terms & tokens
        return len(matches) >= required or any(
            re.search(r"[a-z]", word) and re.search(r"\d", word) for word in matches
        )

    accepted = {i for i, doc in enumerate(docs) if exact(doc)}
    ids = list(dict.fromkeys(doc.id for i, doc in enumerate(docs) if i not in accepted and doc.id))
    if ids and store is not None:
        try:
            vectors = store.get(ids=ids, include=["embeddings"])
            question = store.embeddings.embed_query(topic)
            norm = math.hypot(*question)
            for key, vector in zip(vectors["ids"], vectors["embeddings"]):
                scale = norm * math.hypot(*vector)
                if scale and sum(a * b for a, b in zip(question, vector, strict=True)) >= MIN_COSINE * scale:
                    accepted.update(i for i, doc in enumerate(docs) if doc.id == key)
        except Exception as exc:
            if not accepted:
                raise HTTPException(503, "Document retrieval unavailable. Please retry.") from exc
    return [doc for i, doc in enumerate(docs) if i in accepted]


def retrieve_documents(
    query: str,
    user_id: int | None = None,
    document_id: int | list[int | str] | None = None,
    top_k: int = 6,
    search_type: str = "mmr",
    overview: bool = False,
) -> list:
    """Execute hybrid retrieval (semantic MMR + exact keyword lookup) fused with RRF."""
    semantic_docs: list[LCDocument] = []
    candidate_k = max(top_k * 2, 10)

    methods = [search_type] if search_type == "similarity" else [search_type, "similarity"]
    for method in methods:
        try:
            retriever = get_retriever(
                user_id=user_id, document_id=document_id, top_k=candidate_k, search_type=method
            )
            semantic_docs = retriever.invoke(query)
            break
        except Exception as exc:
            last_error = exc
    else:
        # A keyword hit can still answer the question during a semantic outage.
        matches = _keyword_exact_search(query=query, user_id=user_id, document_id=document_id)
        if matches:
            return (matches if overview else relevant_passages(query, matches, None))[:top_k]
        raise HTTPException(503, "Document retrieval unavailable. Please retry.") from last_error

    keyword_docs = _keyword_exact_search(
        query=query,
        user_id=user_id,
        document_id=document_id,
    )

    if not overview:
        semantic_docs = relevant_passages(query, semantic_docs, retriever.vectorstore)
        keyword_docs = relevant_passages(query, keyword_docs, None)

    if not keyword_docs:
        return semantic_docs[:top_k]

    return rerank_with_rrf([semantic_docs, keyword_docs], query=query, top_k=top_k)
