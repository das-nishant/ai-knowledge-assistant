import re
from sqlalchemy.orm import Session

from langchain_core.messages import HumanMessage, AIMessage
from langchain_groq import ChatGroq
from langchain_core.output_parsers import StrOutputParser

from app.core.config import GROQ_API_KEY, GROQ_MODEL
from app.prompts.rag_prompt import rag_prompt
from app.rag.retriever import retrieve_documents, rerank_with_rrf, build_metadata_filter
from app.rag.vectorstore import get_vectorstore
from app.models.document import Document
import fastapi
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
        print(f"Page-specific search notice: {e}")
        return []


def _run_rag_pipeline(
    message: str,
    history: list,
    user_id: int | None = None,
    document_id: int | None = None,
    db: Session | None = None,
) -> tuple[str, list[dict]]:
    """Retrieve context chunks, enforce token safety budget, and invoke the RAG LLM chain."""
    pending = set()
    if db is not None:
        pending = set(db.scalars(select(Document.id).where(
            Document.user_id == user_id, Document.status == "deleting"
        )))
        if document_id in pending:
            raise fastapi.HTTPException(409, "Document deletion pending.")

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

    docs = [d for d in docs if d.metadata.get("document_id") not in pending]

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
        page_specific_docs = [d for d in page_specific_docs if d.metadata.get("document_id") not in pending]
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

    sources: list[dict] = []
    context_parts: list[str] = []
    seen_context_keys: set[tuple] = set()
    total_chars = 0

    for doc in docs:
        filename = doc.metadata.get("filename", "Document")
        page = doc.metadata.get("page", None)
        chunk_text = doc.page_content
        dedup_key = (filename, page, chunk_text[:160])
        if dedup_key in seen_context_keys:
            continue
        seen_context_keys.add(dedup_key)

        source_obj = {
            "filename": filename,
            "page": page,
            "content": chunk_text[:500] + ("..." if len(chunk_text) > 500 else ""),
        }
        if source_obj not in sources:
            sources.append(source_obj)

        part_str = f"[Source: {filename}, Page: {page if page is not None else 'N/A'}]\n{chunk_text}"
        if total_chars + len(part_str) <= MAX_CONTEXT_CHARS:
            context_parts.append(part_str)
            total_chars += len(part_str)
        else:
            remaining_chars = MAX_CONTEXT_CHARS - total_chars
            if remaining_chars > 200:
                context_parts.append(part_str[:remaining_chars] + "...\n[Context truncated for length]")
            break

    context = "\n\n".join(context_parts) if context_parts else "No relevant context found in uploaded documents."

    chain = get_chain()
    try:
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
            print(f"Token limit fallback triggered: {err_str}")
            try:
                response = chain.invoke(
                    {
                        "history": [],
                        "context": context[:2000],
                        "question": message,
                    }
                )
            except Exception as retry_err:
                print(f"Token limit retry failed: {retry_err}")
                response = "The requested page context is too large for the current API rate limit. Please ask a more focused question."
                sources = []
        else:
            print(f"LLM generation error: {err_str}")
            response = "I encountered a temporary error generating a response. Please try again."
            sources = []

    return response, sources


def generate_response(
    db: Session,
    message: str,
    user_id: int | None = None,
    conversation_id: int | None = None,
    document_id: int | None = None,
):
    if conversation_id is None:
        title = generate_title(message)
        conversation = create_conversation(db=db, user_id=user_id, title=title)
    else:
        conversation = get_conversation(db=db, conversation_id=conversation_id, user_id=user_id)
        if conversation is None:
            title = generate_title(message)
            conversation = create_conversation(db=db, user_id=user_id, title=title)

    previous_messages = get_messages(db=db, conversation_id=conversation.id)
    history = _build_history(previous_messages)

    save_message(
        db=db,
        conversation_id=conversation.id,
        role="user",
        content=message,
    )

    response, sources = _run_rag_pipeline(
        db=db,
        message=message,
        history=history,
        user_id=user_id,
        document_id=document_id,
    )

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
    conversation = get_conversation(db=db, conversation_id=conversation_id, user_id=user_id)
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

    # Remove trailing assistant message(s) after the last user prompt
    for trailing in msgs[last_user_idx + 1:]:
        delete_message(db=db, message=trailing)

    prior_history = _build_history(msgs[:last_user_idx])
    response, sources = _run_rag_pipeline(
        db=db,
        message=last_user_msg.content,
        history=prior_history,
        user_id=user_id,
        document_id=document_id,
    )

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
