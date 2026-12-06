import re
from sqlalchemy.orm import Session

from langchain_core.messages import HumanMessage, AIMessage
from langchain_groq import ChatGroq
from langchain_core.output_parsers import StrOutputParser

from app.core.config import GROQ_API_KEY, GROQ_MODEL
from app.prompts.rag_prompt import rag_prompt
from app.rag.retriever import retrieve_documents
from app.rag.vectorstore import get_vectorstore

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


def extract_target_page(query: str) -> int | None:
    """Extract page number from queries like 'page 1', 'page 12', 'p. 5', 'page number 50'."""
    match = re.search(r'\b(?:page|p\.?)\s*(?:number\s*)?(\d+)\b', query, re.IGNORECASE)
    if match:
        try:
            return int(match.group(1))
        except (ValueError, TypeError):
            return None
    return None


def reformulate_query(message: str, history: list) -> str:
    """
    Given chat history and a follow-up question, rephrase it into a standalone question
    suitable for vector retrieval without changing the intent.
    """
    if not history:
        return message

    pronoun_indicators = {
        "it", "this", "that", "these", "those", "they", "them", "its", "their",
        "why", "how", "what about", "more", "explain", "detail", "tell me more",
    }
    words = set(re.findall(r'\b\w+\b', message.lower()))
    has_pronoun_or_short = len(message.split()) < 8 or bool(words & pronoun_indicators)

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


def _build_history(previous_messages: list) -> list:
    recent_messages = previous_messages[-MAX_HISTORY_MESSAGES:] if previous_messages else []
    history = []
    for msg in recent_messages:
        if msg.role == "user":
            history.append(HumanMessage(content=msg.content[:500]))
        else:
            history.append(AIMessage(content=msg.content[:500]))
    return history


def _run_rag_pipeline(
    message: str,
    history: list,
    user_id: int | None = None,
    document_id: int | None = None,
) -> tuple[str, list[dict]]:
    """Retrieve context chunks, enforce token safety budget, and invoke the RAG LLM chain."""
    search_query = reformulate_query(message, history)

    docs = retrieve_documents(
        query=search_query,
        user_id=user_id,
        document_id=document_id,
        top_k=6,
        search_type="mmr",
    )

    target_page = extract_target_page(message) or extract_target_page(search_query)
    if target_page is not None:
        try:
            vectorstore = get_vectorstore()
            page_filter_conditions = [{"page": target_page}]
            if user_id is not None:
                page_filter_conditions.append({"user_id": int(user_id)})
            if document_id is not None:
                page_filter_conditions.append({"document_id": int(document_id)})

            filter_dict = (
                page_filter_conditions[0]
                if len(page_filter_conditions) == 1
                else {"$and": page_filter_conditions}
            )

            page_specific_docs = vectorstore.similarity_search(
                query=message,
                k=4,
                filter=filter_dict,
            )

            existing_contents = {d.page_content for d in docs}
            extra_docs = [pd for pd in page_specific_docs if pd.page_content not in existing_contents]
            docs = extra_docs + docs
        except Exception as e:
            print(f"Page-specific search notice: {e}")

    sources: list[dict] = []
    context_parts: list[str] = []
    total_chars = 0

    for doc in docs:
        filename = doc.metadata.get("filename", "Document")
        page = doc.metadata.get("page", None)
        chunk_text = doc.page_content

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
