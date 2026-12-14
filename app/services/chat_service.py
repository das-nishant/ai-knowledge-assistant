import re
from fastapi import HTTPException
from sqlalchemy.orm import Session

from langchain_core.messages import HumanMessage, AIMessage
from langchain_groq import ChatGroq
from langchain_core.output_parsers import StrOutputParser

from app.core.events import failure
from app.core.config import GROQ_API_KEY, GROQ_MODEL
from app.prompts.rag_prompt import rag_prompt
from app.rag.retriever import retrieve_documents, rerank_with_rrf, build_metadata_filter
from app.rag.vectorstore import get_vectorstore
from app.models.document import Document
from sqlalchemy import select

from app.repositories.conversation_repository import (
    create_conversation,
    get_conversation,
    touch_conversation,
)
from app.repositories.message_repository import (
    save_message,
    get_messages,
    delete_message,
)

MAX_CONTEXT_CHARS = 8000   # Context character budget for rich multi-page synthesis
MAX_HISTORY_MESSAGES = 6   # Keep last 3 Q&A turns

_LLM_CACHE = None
_CHAIN_CACHE = None


def get_llm() -> ChatGroq:
    global _LLM_CACHE
    if _LLM_CACHE is None:
        _LLM_CACHE = ChatGroq(
            model=GROQ_MODEL,
            api_key=GROQ_API_KEY,
            temperature=0.2,
        )
    return _LLM_CACHE


def get_chain():
    global _CHAIN_CACHE
    if _CHAIN_CACHE is None:
        _CHAIN_CACHE = rag_prompt | get_llm() | StrOutputParser()
    return _CHAIN_CACHE


def generate_title(first_message: str) -> str:
    """Generate a clean 3-6 word title for the conversation based on the initial question."""
    try:
        title_prompt = (
            "Summarize this user question into a short 3-6 word conversation title "
            f"without quotes or punctuation: '{first_message}'"
        )
        res = get_llm().invoke(title_prompt)
        title = res.content.strip().strip('"').strip("'")
        return title if len(title) > 0 else first_message[:30]
    except Exception:
        return first_message[:30] + "..." if len(first_message) > 30 else first_message


def extract_target_pages(query: str, max_pages: int = 4) -> list[int]:
    """Extract single page numbers or short page ranges (e.g. 'page 5', 'pages 10-12', 'pages 3 to 5')."""
    pages: list[int] = []

    # Check page ranges like "pages 10-12" or "pages 10 to 12"
    for start_s, end_s in re.findall(r'\bpages?\s*(\d+)\s*(?:-|to|through)\s*(\d+)\b', query, re.IGNORECASE):
        start, end = int(start_s), int(end_s)
        if 1 <= start <= end:
            for p in range(start, min(end, start + max_pages - 1) + 1):
                if p not in pages:
                    pages.append(p)

    # Check individual page mentions like "page 12", "p. 5", "page number 50"
    for p_s in re.findall(r'\b(?:page|p\.?)\s*(?:number\s*)?(\d+)\b', query, re.IGNORECASE):
        p = int(p_s)
        if p >= 1 and p not in pages:
            pages.append(p)
        if len(pages) >= max_pages:
            break

    return pages[:max_pages]


def extract_target_page(query: str) -> int | None:
    """Extract the primary page number from queries like 'page 1', 'p. 5', 'page number 50'."""
    pages = extract_target_pages(query, max_pages=1)
    return pages[0] if pages else None


def _is_overview_query(query: str) -> bool:
    lowered = query.lower()
    overview_markers = (
        "summarize", "summary", "overview", "what is this document about",
        "what is the pdf about", "main topics", "key takeaways", "table of contents",
    )
    return any(marker in lowered for marker in overview_markers)


def _is_comparative_or_multipart(query: str) -> bool:
    lowered = query.lower()
    markers = ("compare", "difference between", "differences between", " vs ", "versus", "contrast")
    return any(m in lowered for m in markers)


def reformulate_query(message: str, history: list) -> str:
    """
    Given chat history and a follow-up question, rephrase it into a standalone question
    suitable for vector retrieval without changing the intent.
    """
    if not history:
        return message

    pronoun_words = {
        "it", "this", "that", "these", "those", "they", "them", "its", "their",
        "why", "how", "more", "explain", "detail",
    }
    follow_up_phrases = ("what about", "tell me more", "go on", "elaborate on")
    lowered = message.lower()
    words = set(re.findall(r'\b\w+\b', lowered))
    has_pronoun_or_short = (
        len(message.split()) < 8
        or bool(words & pronoun_words)
        or any(phrase in lowered for phrase in follow_up_phrases)
    )

    if not has_pronoun_or_short:
        return message

    try:
        history_summary = "\n".join(
            [f"{'User' if isinstance(m, HumanMessage) else 'Assistant'}: {m.content[:200]}" for m in history[-4:]]
        )
        prompt = (
            "Given the chat history below and a follow-up question, rephrase the follow-up question "
            "to be a standalone search query containing all necessary context and subject matter. "
            "Do not answer the question. Only output the rephrased standalone query in one concise sentence.\n\n"
            f"Chat History:\n{history_summary}\n\n"
            f"Follow-up Question: {message}\n\n"
            "Standalone Query:"
        )
        res = get_llm().invoke(prompt)
        standalone = res.content.strip().strip('"').strip("'")
        return standalone if len(standalone) > 3 else message
    except Exception:
        return message


def plan_search_queries(message: str, history: list) -> list[str]:
    """Generate 1-3 focused retrieval queries (including sub-queries for comparisons)."""
    primary = reformulate_query(message, history)
    queries = [primary]

    if _is_comparative_or_multipart(primary):
        try:
            prompt = (
                "Break this comparison or multi-part question into 2 short, distinct search queries "
                "(one per line, no numbering or bullets) to retrieve relevant document sections:\n\n"
                f"Question: {primary}"
            )
            res = get_llm().invoke(prompt)
            for line in res.content.splitlines():
                cleaned = line.strip().lstrip("-*0123456789. ").strip('"').strip("'")
                if len(cleaned) > 4 and cleaned not in queries:
                    queries.append(cleaned)
                if len(queries) >= 3:
                    break
        except Exception:
            pass

    return queries


def _build_history(previous_messages: list) -> list:
    recent_messages = previous_messages[-MAX_HISTORY_MESSAGES:] if previous_messages else []
    history = []
    for msg in recent_messages:
        if msg.role == "user":
            history.append(HumanMessage(content=msg.content[:500]))
        else:
            history.append(AIMessage(content=msg.content[:500]))
    return history


def _fetch_page_docs(
    query: str,
    pages: list[int],
    user_id: int | None = None,
    document_id: int | None = None,
    k_per_page: int = 3,
) -> list:
    if not pages:
        return []
    try:
        vectorstore = get_vectorstore()
        collected = []
        for page_num in pages:
            filter_dict = build_metadata_filter(
                user_id=user_id,
                document_id=document_id,
                page=page_num,
            )
            collected.extend(
                vectorstore.similarity_search(query=query, k=k_per_page, filter=filter_dict)
            )
        return collected
    except Exception as e:
        failure("page_search_failed", e, document_id)
        return []


def _build_context(docs: list, budget: int) -> tuple[str, list[dict]]:
    """Only expose excerpts actually included in this generation attempt."""
    parts = []
    sources = []
    seen = set()
    for doc in docs:
        filename = doc.metadata.get("filename", "Document")
        page = doc.metadata.get("page")
        key = (doc.metadata.get("document_id"), filename, page, doc.page_content)
        if key in seen:
            continue
        seen.add(key)
        header = f"[Source: {filename}, Page: {page if page is not None else 'N/A'}]\n"
        available = budget - len(header) - (2 if parts else 0)
        if available <= 0:
            break
        excerpt = doc.page_content[:available]
        if not excerpt.strip():
            continue
        parts.append(header + excerpt)
        sources.append({
            "filename": filename,
            "page": page,
            "content": excerpt[:500] + ("..." if len(excerpt) > 500 else ""),
        })
        budget = available - len(excerpt)
    return "\n\n".join(parts) or "No relevant context found in uploaded documents.", sources


def _run_rag_pipeline(
    message: str,
    history: list,
    user_id: int | None = None,
    document_id: int | None = None,
    db: Session | None = None,
) -> tuple[str, list[dict]]:
    """Retrieve context chunks, enforce token safety budget, and invoke the RAG LLM chain."""
    if db is not None and document_id is not None:
        status = db.scalar(select(Document.status).where(
            Document.user_id == user_id, Document.id == document_id
        ))
        if status is None:
            raise HTTPException(404, "Document not found.")
        if status != "indexed":
            raise HTTPException(409, "Document is not ready for chat.")

    search_queries = plan_search_queries(message, history)
    primary_query = search_queries[0]

    ranked_lists = [
        retrieve_documents(
            query=q,
            user_id=user_id,
            document_id=document_id,
            top_k=6,
            search_type="mmr",
        )
        for q in search_queries
    ]
    docs = (
        ranked_lists[0]
        if len(ranked_lists) == 1
        else rerank_with_rrf(ranked_lists, query=primary_query, top_k=6)
    )

    # Smart page / page-range extraction & broad overview intro boosting
    target_pages = extract_target_pages(message) or extract_target_pages(primary_query)
    if not target_pages and _is_overview_query(primary_query):
        target_pages = [1, 2]

    if target_pages:
        page_specific_docs = _fetch_page_docs(
            query=message,
            pages=target_pages,
            user_id=user_id,
            document_id=document_id,
            k_per_page=3 if len(target_pages) > 1 else 4,
        )
        if page_specific_docs:
            existing_keys = {
                (d.metadata.get("filename"), d.metadata.get("page"), d.page_content[:160])
                for d in docs
            }
            extra_docs = [
                pd for pd in page_specific_docs
                if (pd.metadata.get("filename"), pd.metadata.get("page"), pd.page_content[:160]) not in existing_keys
            ]
            docs = extra_docs + docs

    # Check both retrieval paths against current SQL state before generation.
    if db is not None and docs:
        candidates = {d.metadata.get("document_id") for d in docs}
        allowed = set(db.scalars(select(Document.id).where(
            Document.id.in_([i for i in candidates if isinstance(i, int)]),
            Document.user_id == user_id, Document.status == "indexed",
        )))
        if document_id is not None:
            allowed.intersection_update({document_id})
        docs = [d for d in docs if d.metadata.get("document_id") in allowed
                and d.metadata.get("user_id") == user_id]

    context, sources = _build_context(docs, MAX_CONTEXT_CHARS)

    try:
        chain = get_chain()
        response = chain.invoke(
            {
                "history": history,
                "context": context,
                "question": message,
            }
        )
    except Exception as e:
        err_str = str(e)
        if "413" in err_str or "rate_limit_exceeded" in err_str or "TPM" in err_str:
            failure("context_retry", e, document_id)
            try:
                context, sources = _build_context(docs, 2000)
                response = chain.invoke(
                    {
                        "history": [],
                        "context": context,
                        "question": message,
                    }
                )
            except Exception as retry_err:
                failure("generation_retry_failed", retry_err, document_id)
                raise HTTPException(503, "Generation limit reached. Please retry later.") from retry_err
        else:
            failure("generation_failed", e, document_id)
            raise HTTPException(503, "Answer generation unavailable. Please retry.") from e

    if not response or not response.strip():
        raise HTTPException(503, "Empty answer. Please retry.")
    return response, sources


def generate_response(
    db: Session,
    message: str,
    user_id: int | None = None,
    conversation_id: int | None = None,
    document_id: int | None = None,
):
    conversation = None
    history = []
    if conversation_id is not None:
        conversation = get_conversation(db=db, conversation_id=conversation_id, user_id=user_id, lock=True)
        if conversation is None:
            raise HTTPException(404, "Conversation not found")
        history = _build_history(get_messages(db=db, conversation_id=conversation.id))

    response, sources = _run_rag_pipeline(
        db=db,
        message=message,
        history=history,
        user_id=user_id,
        document_id=document_id,
    )

    # Repositories flush only. The final touch commits the entire exchange.
    if conversation is None:
        conversation = create_conversation(db=db, user_id=user_id, title=generate_title(message))
    save_message(db=db, conversation_id=conversation.id, role="user", content=message)
    save_message(
        db=db,
        conversation_id=conversation.id,
        role="assistant",
        content=response,
        sources=sources,
    )

    touch_conversation(db=db, conversation=conversation)

    return {
        "response": response,
        "conversation_id": conversation.id,
        "title": conversation.title,
        "sources": sources,
    }


def regenerate_last_response(
    db: Session,
    user_id: int,
    conversation_id: int,
    document_id: int | None = None,
) -> dict | None:
    """Regenerate the last assistant response for a conversation without duplicating the user prompt."""
    conversation = get_conversation(db=db, conversation_id=conversation_id, user_id=user_id, lock=True)
    if conversation is None:
        return None

    msgs = get_messages(db=db, conversation_id=conversation.id)
    last_user_idx = None
    for idx in range(len(msgs) - 1, -1, -1):
        if msgs[idx].role == "user":
            last_user_idx = idx
            break

    if last_user_idx is None:
        raise ValueError("No user prompt found in this conversation to regenerate.")

    last_user_msg = msgs[last_user_idx]

    prior_history = _build_history(msgs[:last_user_idx])
    response, sources = _run_rag_pipeline(
        db=db,
        message=last_user_msg.content,
        history=prior_history,
        user_id=user_id,
        document_id=document_id,
    )

    # Remove trailing assistant message(s) after the last user prompt
    for trailing in msgs[last_user_idx + 1:]:
        delete_message(db=db, message=trailing)

    save_message(
        db=db,
        conversation_id=conversation.id,
        role="assistant",
        content=response,
        sources=sources,
    )

    touch_conversation(db=db, conversation=conversation)

    return {
        "response": response,
        "conversation_id": conversation.id,
        "title": conversation.title,
        "sources": sources,
    }
