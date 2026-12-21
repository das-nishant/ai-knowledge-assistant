import json
import re
from collections.abc import Iterator
from fastapi import HTTPException
from sqlalchemy.orm import Session

from langchain_core.messages import HumanMessage, AIMessage
from langchain_groq import ChatGroq
from langchain_core.output_parsers import StrOutputParser

from app.core.events import failure
from app.services.provider_errors import EmptyOutput, provider_error, provider_limit
from app.services.usage_service import reserve_generation
from app.core.config import GROQ_API_KEY, GROQ_MODEL
from app.prompts.rag_prompt import rag_prompt
from app.rag.retriever import (
    PAGE_REFERENCE, PAGE_SPAN, relevant_passages, retrieve_documents,
    rerank_with_rrf, build_metadata_filter, chunk_key,
)
from app.rag.vectorstore import get_vectorstore
from app.models.document import Document
from app.models import Conversation, Message
from sqlalchemy import select

from app.repositories.conversation_repository import (
    create_conversation,
    get_conversation,
    touch_conversation,
)
from app.repositories.message_repository import (
    save_message,
    messages_query,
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


def extract_target_pages(query: str, max_pages: int = 10) -> list[int]:
    """Extract single page numbers or page ranges (e.g. 'page 5', 'pages 10-12', 'pages 1 to 10')."""
    pages: list[int] = []

    # Match the entire list so "pages 2, 4 and 6" cannot become a library search.
    for match in PAGE_REFERENCE.finditer(query):
        for part in re.finditer(PAGE_SPAN, match[1], re.IGNORECASE):
            numbers = re.findall(r"\d+", part[0])
            if any(len(n) > 9 for n in numbers):
                raise HTTPException(422, "Choose a valid page number.")
            start, end = int(numbers[0]), int(numbers[-1])
            if not 1 <= start <= end:
                raise HTTPException(422, "Choose a valid page or ascending page range starting at 1.")
            for page in range(start, end + 1):
                if page not in pages:
                    pages.append(page)
                if len(pages) >= max_pages:
                    return pages

    return pages[:max_pages]


def extract_target_page(query: str) -> int | None:
    """Extract the primary page number from queries like 'page 1', 'p. 5', 'page number 50'."""
    pages = extract_target_pages(query, max_pages=1)
    return pages[0] if pages else None


# These controls request a whole-library operation. A topic appended to a
# template must still go through relevance filtering.
_QUICK_OVERVIEWS = {
    "provide a clear, structured summary of the key topics, main findings, and conclusions from the selected document(s)",
    "create a 5-question multiple-choice quiz based on the selected document(s) to test my understanding, "
    "with the answer key at the bottom",
    "extract all action items, tasks, deadlines, and key dates mentioned in the selected document(s) as a structured checklist",
    "explain the core concepts in the selected document(s) in simple, beginner-friendly language with clear examples",
}


def _is_overview_query(query: str) -> bool:
    """Only skip relevance checks for an overview with no specific subject."""
    text = " ".join(query.casefold().split()).strip(" .?!")
    if text in _QUICK_OVERVIEWS:
        return True
    text = PAGE_REFERENCE.sub("page", text)
    if not re.search(r"\b(?:summari[sz]e|summary|overview|topics|takeaways|concepts|details|"
                     r"everything|covered|contents|about|action items)\b", text):
        return False
    # Treat common output formats as a summary only as complete phrases.
    # "Executive compensation" and other subjects still require evidence.
    text = re.sub(r"\b(?:executive|one[- ]page|bullet[- ]point|high[- ]level) (summary|overview)\b",
                  r"\1", text)
    # Match the entire request. Any remaining subject words require evidence.
    generic = {
        "a", "an", "the", "my", "our", "this", "these", "all", "each", "every", "whole", "entire",
        "please", "can", "could", "you", "give", "me", "provide", "write", "show", "list", "explain",
        "short", "brief", "detailed", "concise", "full", "general", "main", "key", "core", "high", "level",
        "summarize", "summarise", "summary", "overview", "what", "is", "are", "about", "covered", "mentioned",
        "topics", "takeaways", "concepts", "details", "everything", "table", "contents", "action", "items",
        "in", "of", "on", "for", "from", "and", "uploaded", "selected", "attached", "document", "documents",
        "file", "files", "pdf", "pdfs", "page", "text", "material", "it",
        "report", "reports", "article", "articles", "paper", "papers", "book", "books",
        "create", "generate", "prepare", "produce", "make", "as",
    }
    return all(word in generic for word in re.findall(r"\w+", text))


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
    document_id: int | list[int | str] | None = None,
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
        return collected if _is_overview_query(query) else relevant_passages(query, collected, vectorstore)
    except Exception as e:
        failure("page_search_failed", e, document_id if isinstance(document_id, int) else None)
        raise HTTPException(503, "Page retrieval unavailable. Please retry.") from e


def _clean_source_snippet(text: str, max_len: int = 900) -> str:
    cleaned = re.sub(r"^Page\s+\d+\s+of\s+[^:\n]+:\s*", "", (text or "").strip())
    if len(cleaned) <= max_len:
        return cleaned
    cut = cleaned.rfind(" ", 0, max_len + 1)
    if cut < max_len // 2:
        cut = max_len
    return cleaned[:cut].rstrip() + "..."


def _build_context(docs: list, budget: int, pages: list[int] | None = None) -> tuple[str, list[dict]]:
    """Reserve space for each requested page before spending it on extra chunks."""
    if not pages:
        return _pack_excerpts(docs, budget)

    remaining = budget - 2 * (len(pages) - 1)
    parts, sources = [], []
    for index, page in enumerate(pages):
        page_docs = [doc for doc in docs if doc.metadata.get("page") == page]
        allowance = remaining // (len(pages) - index)
        try:
            part, citations = _pack_excerpts(page_docs, allowance)
        except HTTPException as exc:
            if exc.status_code != 422:
                raise
            raise HTTPException(422, "Cannot fit evidence from every page. Request fewer pages.") from exc
        remaining -= len(part)
        parts.append(part)
        sources.extend(citations)
    return "\n\n".join(parts), sources


def _pack_excerpts(docs: list, budget: int) -> tuple[str, list[dict]]:
    """Only expose excerpts actually included in this generation attempt."""
    parts = []
    sources: list[dict] = []
    source_index_by_page: dict[tuple, int] = {}
    seen = set()
    for doc in docs:
        filename = doc.metadata.get("filename", "Document")
        page = doc.metadata.get("page")
        key = chunk_key(doc.metadata, doc.page_content)
        if key in seen:
            continue
        seen.add(key)
        source_id = doc.metadata.get("document_id")
        label = f"{filename} (#{source_id})" if source_id is not None else filename
        header = f"[Source: {label}, Page: {page if page is not None else 'N/A'}]\n"
        available = budget - len(header) - (2 if parts else 0)
        if available <= 0:
            break
        # The source header already names the file and page. Avoid spending
        # a small retry allowance on the same synthetic header twice.
        content = doc.page_content.removeprefix(f"Page {page} of {filename}: ").lstrip()
        excerpt = content[:available]
        if not excerpt.strip():
            continue
        parts.append(header + excerpt)

        snippet = _clean_source_snippet(excerpt, max_len=900)
        page_key = (source_id, filename, page)
        if page_key in source_index_by_page:
            existing = sources[source_index_by_page[page_key]]
            if snippet and snippet not in existing["content"]:
                combined = f"{existing['content']}\n\n---\n\n{snippet}"
                existing["content"] = combined if len(combined) <= 1400 else existing["content"]
        else:
            source_index_by_page[page_key] = len(sources)
            sources.append({
                "document_id": source_id,
                "filename": filename,
                "page": page,
                "content": snippet,
            })
        budget = available - len(excerpt)
    if not sources:
        raise HTTPException(
            422, "No supporting passages found. Try rephrasing your question or choosing another document."
        )
    return "\n\n".join(parts), sources


def _prepare_rag_context(
    message: str,
    history: list,
    user_id: int | None = None,
    document_id: int | None = None,
    db: Session | None = None,
    folder: str | None = None,
) -> tuple[list, str, list[dict]]:
    """Validate document scope, retrieve/rerank chunks, and build the context budget."""
    clean_folder = folder.strip() if folder and folder.strip() else None
    if folder is not None and (not clean_folder or len(clean_folder) > 60):
        raise HTTPException(400, "Choose a valid folder.")
    if clean_folder and document_id is not None:
        raise HTTPException(400, "Select either a folder or a document.")
    if db is not None and document_id is not None:
        status = db.scalar(select(Document.status).where(
            Document.user_id == user_id, Document.id == document_id
        ))
        if status is None:
            raise HTTPException(404, "Document not found.")
        if status != "indexed":
            raise HTTPException(409, "Document is not ready for chat.")

    scope = document_id
    if db is not None:
        query = select(Document.id, Document.index_key).where(
            Document.user_id == user_id, Document.status == "indexed"
        )
        if document_id is not None:
            query = query.where(Document.id == document_id)
        elif clean_folder is not None:
            query = query.where(Document.folder == clean_folder)
        scope = [key or doc_id for doc_id, key in db.execute(query)]
        db.rollback()  # Release the read connection during retrieval.
        if not scope:
            if clean_folder:
                raise HTTPException(409, "No indexed documents available in this folder.")
            raise HTTPException(409, "Upload a document and wait for indexing before asking a question.")

    requested_pages = extract_target_pages(message, 11)
    if len(requested_pages) > 10:
        raise HTTPException(422, "Please request at most 10 pages at a time.")

    # Query planning itself may call the model.
    if db is not None and user_id is not None:
        reserve_generation(db, user_id)
    search_queries = plan_search_queries(message, history)
    primary_query = search_queries[0]

    is_overview = _is_overview_query(message) and _is_overview_query(primary_query)
    if not is_overview and _is_overview_query(primary_query):
        # A query rewrite must not erase a topic supplied by the user.
        search_queries = [message]
        primary_query = message
    top_k = 10 if is_overview else 6
    ranked_lists = [
        retrieve_documents(
            query=q,
            user_id=user_id,
            document_id=scope,
            top_k=top_k,
            search_type="mmr",
            overview=is_overview,
        )
        for q in search_queries if scope != []
    ]
    docs = [] if not ranked_lists else (
        ranked_lists[0]
        if len(ranked_lists) == 1
        else rerank_with_rrf(ranked_lists, query=primary_query, top_k=top_k)
    )

    # Smart page / page-range extraction & broad overview distributed sampling
    target_pages = requested_pages or extract_target_pages(primary_query)
    if not target_pages and is_overview:
        target_pages = [1, 2]
        if db is not None and document_id is not None:
            page_total = db.scalar(select(Document.page_count).where(
                Document.user_id == user_id, Document.id == document_id
            )) or 0
            if page_total >= 4:
                sample_count = min(8, page_total)
                target_pages = []
                for i in range(sample_count):
                    p = round(1 + i * (page_total - 1) / (sample_count - 1))
                    if p not in target_pages:
                        target_pages.append(p)

    if target_pages and scope != []:
        k_per_page = 1 if len(target_pages) >= 5 else (2 if len(target_pages) > 1 else 4)
        try:
            page_specific_docs = _fetch_page_docs(
                query=message,
                pages=target_pages,
                user_id=user_id,
                document_id=scope,
                k_per_page=k_per_page,
            )
        except HTTPException as exc:
            # Automatic overview sampling is optional when semantic retrieval
            # already produced evidence. Explicit page lookups are required.
            if requested_pages or not docs or exc.status_code != 503:
                raise
            page_specific_docs = []
        if page_specific_docs:
            # Prioritize requested pages even when semantic search returned them last.
            # _build_context deduplicates by full chunk identity within the budget.
            docs = page_specific_docs + docs

    # Check both retrieval paths against current SQL state before generation.
    if db is not None and docs:
        candidates = {d.metadata.get("document_id") for d in docs}
        allowed_query = select(Document.id, Document.index_key).where(
            Document.id.in_([i for i in candidates if isinstance(i, int)]),
            Document.user_id == user_id, Document.status == "indexed",
        )
        if document_id is None and clean_folder is not None:
            allowed_query = allowed_query.where(Document.folder == clean_folder)
        allowed = dict(db.execute(allowed_query).all())
        if document_id is not None:
            allowed = {i: key for i, key in allowed.items() if i == document_id}
        docs = [d for d in docs if d.metadata.get("document_id") in allowed
                and d.metadata.get("user_id") == user_id
                and d.metadata.get("index_key") == allowed[d.metadata["document_id"]]]

    if db is not None:
        db.rollback()  # Do not hold locks during inference.
    if requested_pages:
        # Both semantic candidates and page lookups must respect explicit pages.
        # Overview samples alone do not restrict the rest of the document.
        docs = [doc for doc in docs if doc.metadata.get("page") in requested_pages]
        found = {doc.metadata["page"] for doc in docs if doc.page_content.strip()}
        missing = [str(page) for page in requested_pages if page not in found]
        if missing:
            raise HTTPException(422, "No supporting passages found on requested page(s) "
                                + ", ".join(missing) + ". Check the page numbers or rephrase your question.")
    context_budget = 12000 if (target_pages or is_overview) else MAX_CONTEXT_CHARS
    context, sources = _build_context(docs, context_budget, requested_pages)
    return docs, context, sources


def _run_rag_pipeline(
    message: str,
    history: list,
    user_id: int | None = None,
    document_id: int | None = None,
    db: Session | None = None,
    folder: str | None = None,
) -> tuple[str, list[dict]]:
    """Retrieve context chunks, enforce token safety budget, and invoke the RAG LLM chain."""
    docs, context, sources = _prepare_rag_context(
        message=message,
        history=history,
        user_id=user_id,
        document_id=document_id,
        db=db,
        folder=folder,
    )

    try:
        chain = get_chain()
    except Exception as exc:
        failure("generation_failed", exc, document_id)
        raise provider_error(exc) from exc

    for attempt in range(2):
        try:
            response = chain.invoke({"history": history, "context": context, "question": message})
            if not response or not response.strip():
                raise EmptyOutput()
            break
        except Exception as exc:
            if attempt == 0 and provider_limit(exc):
                failure("context_retry", exc, document_id)
                context, sources = _build_context(docs, 2000, extract_target_pages(message))
                history = []
                continue
            failure("generation_retry_failed" if attempt else "generation_failed", exc, document_id)
            raise provider_error(exc) from exc
    return response, sources


def _lock_unchanged(db: Session, user_id: int, conversation_id: int, latest_id: int | None):
    # SQLite ignores FOR UPDATE. Reserve the writer before checking the latest message.
    if db.get_bind().dialect.name == "sqlite":
        conn = db.connection()
        if not conn.connection.driver_connection.in_transaction:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
    conversation = db.query(Conversation).filter_by(
        id=conversation_id, user_id=user_id
    ).with_for_update().first()
    if not conversation:
        raise HTTPException(404, "Conversation not found")
    latest = messages_query(db, conversation_id).first()
    if (latest.id if latest else None) != latest_id:
        raise HTTPException(409, "Conversation changed. Reload before retrying.")
    return conversation


def generate_response(
    db: Session,
    message: str,
    user_id: int,
    conversation_id: int | None = None,
    document_id: int | None = None,
    folder: str | None = None,
    *, use_saved_scope: bool = False,
):
    recent = []
    if conversation_id is not None:
        conversation = get_conversation(db, conversation_id, user_id)
        if not conversation:
            raise HTTPException(404, "Conversation not found")
        if use_saved_scope:
            document_id, folder = conversation.scope_document_id, conversation.scope_folder
        recent = messages_query(db, conversation_id).limit(MAX_HISTORY_MESSAGES).all()
    latest_id = recent[0].id if recent else None
    history = _build_history(recent[::-1])
    # Release the read transaction while waiting for remote inference.
    db.rollback()
    response, sources = _run_rag_pipeline(
        message, history, user_id, document_id, db=db, folder=folder
    )
    title = generate_title(message) if conversation_id is None else None

    # Save the complete turn or nothing, including a new conversation.
    with db.begin():
        if conversation_id is None:
            conversation = create_conversation(db, user_id, title)
        else:
            conversation = _lock_unchanged(db, user_id, conversation_id, latest_id)
        save_message(db, conversation.id, "user", message)
        save_message(db, conversation.id, "assistant", response, sources)
        touch_conversation(db, conversation, document_id=document_id, folder=folder)
        return {"response": response, "conversation_id": conversation.id,
                "title": conversation.title, "sources": sources}


def regenerate_last_response(
    db: Session,
    user_id: int,
    conversation_id: int,
    document_id: int | None = None,
    folder: str | None = None,
    *, use_saved_scope: bool = False,
):
    conversation = get_conversation(db, conversation_id, user_id)
    if not conversation:
        return None
    if use_saved_scope:
        document_id, folder = conversation.scope_document_id, conversation.scope_folder
    recent = messages_query(db, conversation_id).limit(MAX_HISTORY_MESSAGES + 2).all()
    prompt_idx = next((i for i, msg in enumerate(recent) if msg.role == "user"), None)
    if prompt_idx is None:
        raise ValueError("No recent user prompt found to regenerate.")

    latest_id = recent[0].id
    previous_ids = [msg.id for msg in recent[:prompt_idx]]
    had_sources = any(msg.sources for msg in recent[:prompt_idx])
    prompt = recent[prompt_idx].content
    history = _build_history(recent[prompt_idx + 1:][::-1])
    db.rollback()
    response, sources = _run_rag_pipeline(
        prompt, history, user_id, document_id, db=db, folder=folder
    )
    if not sources and had_sources:
        raise HTTPException(503, "Could not retrieve supporting documents. Original answer kept.")

    with db.begin():
        conversation = _lock_unchanged(db, user_id, conversation_id, latest_id)
        # Insert before deleting so SQLite cannot recycle the latest message ID.
        save_message(db, conversation_id, "assistant", response, sources)
        if previous_ids:
            db.query(Message).filter(Message.id.in_(previous_ids)).delete(synchronize_session=False)
        touch_conversation(db, conversation, document_id=document_id, folder=folder)
        return {"response": response, "conversation_id": conversation_id,
                "title": conversation.title, "sources": sources}


def _sse_event(payload: dict) -> str:
    return f"data: {json.dumps(payload)}\n\n"


def _provider_event(exc: Exception) -> str:
    error = provider_error(exc)
    return _sse_event({"type": "error", "status": error.status_code, "detail": error.detail})


def _stream_rag_events(
    message: str,
    history: list,
    docs: list,
    context: str,
    sources: list[dict],
    document_id: int | None,
    on_complete,
) -> Iterator[str]:
    """Shared SSE token streamer with rate-limit fallback and atomic completion callback."""
    try:
        chain = get_chain()
    except Exception as exc:
        failure("stream_initialization_failed", exc, document_id)
        yield _provider_event(exc)
        return

    chunks: list[str] = []
    for attempt in range(2):
        try:
            for token in chain.stream({"history": history, "context": context, "question": message}):
                if token:
                    chunks.append(token)
                    yield _sse_event({"type": "token", "content": token})
            full_response = "".join(chunks)
            if not full_response.strip():
                raise EmptyOutput()
            break
        except Exception as exc:
            if attempt == 0 and not chunks and provider_limit(exc):
                failure("context_retry", exc, document_id)
                try:
                    context, sources = _build_context(docs, 2000, extract_target_pages(message))
                except HTTPException as err:
                    yield _sse_event({"type": "error", "status": err.status_code, "detail": err.detail})
                    return
                history = []
                continue
            failure("generation_retry_failed" if attempt else "generation_failed", exc, document_id)
            yield _provider_event(exc)
            return

    try:
        done_payload = on_complete(full_response, sources)
        yield _sse_event({"type": "done", **done_payload})
    except HTTPException as http_err:
        yield _sse_event({"type": "error", "detail": http_err.detail})
    except Exception as save_err:
        failure("stream_save_failed", save_err, document_id)
        yield _sse_event({"type": "error", "detail": "Failed to save streamed response. Please retry."})


def stream_response(
    db: Session,
    message: str,
    user_id: int,
    conversation_id: int | None = None,
    document_id: int | None = None,
    folder: str | None = None,
    *, use_saved_scope: bool = False,
) -> Iterator[str]:
    """Stream RAG tokens as Server-Sent Events and persist the completed turn."""
    recent = []
    if conversation_id is not None:
        conversation = get_conversation(db, conversation_id, user_id)
        if not conversation:
            raise HTTPException(404, "Conversation not found")
        if use_saved_scope:
            document_id, folder = conversation.scope_document_id, conversation.scope_folder
        recent = messages_query(db, conversation_id).limit(MAX_HISTORY_MESSAGES).all()
    latest_id = recent[0].id if recent else None
    history = _build_history(recent[::-1])
    db.rollback()

    docs, context, sources = _prepare_rag_context(
        message=message,
        history=history,
        user_id=user_id,
        document_id=document_id,
        db=db,
        folder=folder,
    )

    def _complete_turn(full_response: str, final_sources: list[dict]) -> dict:
        title = generate_title(message) if conversation_id is None else None
        with db.begin():
            if conversation_id is None:
                conversation = create_conversation(db, user_id, title)
            else:
                conversation = _lock_unchanged(db, user_id, conversation_id, latest_id)
            save_message(db, conversation.id, "user", message)
            save_message(db, conversation.id, "assistant", full_response, final_sources)
            touch_conversation(db, conversation, document_id=document_id, folder=folder)
            return {
                "conversation_id": conversation.id,
                "title": conversation.title,
                "sources": final_sources,
            }

    return _stream_rag_events(
        message=message,
        history=history,
        docs=docs,
        context=context,
        sources=sources,
        document_id=document_id,
        on_complete=_complete_turn,
    )


def stream_regenerate_last_response(
    db: Session,
    user_id: int,
    conversation_id: int,
    document_id: int | None = None,
    folder: str | None = None,
    *, use_saved_scope: bool = False,
) -> Iterator[str] | None:
    """Stream regenerated reply as SSE and replace the previous assistant answer atomically."""
    conversation = get_conversation(db, conversation_id, user_id)
    if not conversation:
        return None
    if use_saved_scope:
        document_id, folder = conversation.scope_document_id, conversation.scope_folder
    recent = messages_query(db, conversation_id).limit(MAX_HISTORY_MESSAGES + 2).all()
    prompt_idx = next((i for i, msg in enumerate(recent) if msg.role == "user"), None)
    if prompt_idx is None:
        raise ValueError("No recent user prompt found to regenerate.")

    latest_id = recent[0].id
    previous_ids = [msg.id for msg in recent[:prompt_idx]]
    had_sources = any(msg.sources for msg in recent[:prompt_idx])
    prompt = recent[prompt_idx].content
    history = _build_history(recent[prompt_idx + 1:][::-1])
    db.rollback()

    docs, context, sources = _prepare_rag_context(
        message=prompt,
        history=history,
        user_id=user_id,
        document_id=document_id,
        db=db,
        folder=folder,
    )
    if not sources and had_sources:
        raise HTTPException(503, "Could not retrieve supporting documents. Original answer kept.")

    def _complete_regenerate(full_response: str, final_sources: list[dict]) -> dict:
        with db.begin():
            conversation = _lock_unchanged(db, user_id, conversation_id, latest_id)
            save_message(db, conversation_id, "assistant", full_response, final_sources)
            if previous_ids:
                db.query(Message).filter(Message.id.in_(previous_ids)).delete(synchronize_session=False)
            touch_conversation(db, conversation, document_id=document_id, folder=folder)
            return {
                "conversation_id": conversation_id,
                "title": conversation.title,
                "sources": final_sources,
            }

    return _stream_rag_events(
        message=prompt,
        history=history,
        docs=docs,
        context=context,
        sources=sources,
        document_id=document_id,
        on_complete=_complete_regenerate,
    )
