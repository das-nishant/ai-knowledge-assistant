"""Per-user document, storage, and daily query quota tracking and enforcement."""
from datetime import datetime, timezone
from fastapi import HTTPException, status
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.config import (
    USER_DAILY_QUERY_LIMIT,
    USER_DOCUMENT_LIMIT,
    USER_STORAGE_LIMIT_BYTES,
)
from app.models import Conversation, Document, Message


def get_user_usage(db: Session, user_id: int) -> dict:
    doc_count, storage_used = (
        db.query(
            func.count(Document.id),
            func.coalesce(func.sum(Document.file_size), 0),
        )
        .filter(Document.user_id == user_id)  # Pending deletions still occupy disk.
        .one()
    )

    utc_midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    queries_today = (
        db.query(func.count(Message.id))
        .join(Conversation, Message.conversation_id == Conversation.id)
        .filter(
            Conversation.user_id == user_id,
            Message.role == "user",
            Message.created_at >= utc_midnight,
        )
        .scalar()
        or 0
    )

    return {
        "documents_used": int(doc_count or 0),
        "documents_limit": USER_DOCUMENT_LIMIT,
        "storage_bytes_used": int(storage_used or 0),
        "storage_bytes_limit": USER_STORAGE_LIMIT_BYTES,
        "queries_today": int(queries_today),
        "queries_daily_limit": USER_DAILY_QUERY_LIMIT,
    }


def enforce_document_quota(db: Session, user_id: int, incoming_bytes: int = 0) -> None:
    usage = get_user_usage(db, user_id)
    if usage["documents_used"] >= usage["documents_limit"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Document quota reached ({usage['documents_limit']} documents max). Delete unused files to upload more.",
        )
    if incoming_bytes > 0 and usage["storage_bytes_used"] + incoming_bytes > usage["storage_bytes_limit"]:
        limit_mb = usage["storage_bytes_limit"] // (1024 * 1024)
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Storage quota exceeded ({limit_mb} MB max). Delete unused files to free space.",
        )


def enforce_query_quota(db: Session, user_id: int) -> None:
    usage = get_user_usage(db, user_id)
    if usage["queries_today"] >= usage["queries_daily_limit"]:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Daily query limit reached ({usage['queries_daily_limit']} messages/day). Please try again tomorrow.",
        )
