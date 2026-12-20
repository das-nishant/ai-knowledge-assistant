"""Per-user document, storage, and daily query quota tracking and enforcement."""
from datetime import datetime, timezone
from fastapi import HTTPException, status
from sqlalchemy import case, func, select, update
from sqlalchemy.orm import Session

from app.core.config import (
    USER_DAILY_QUERY_LIMIT,
    USER_DOCUMENT_LIMIT,
    USER_STORAGE_LIMIT_BYTES,
)
from app.models import Document, User


def get_user_usage(db: Session, user_id: int) -> dict:
    doc_count, storage_used = (
        db.query(
            func.count(Document.id),
            func.coalesce(func.sum(Document.file_size), 0),
        )
        .filter(Document.user_id == user_id)  # Pending deletions still occupy disk.
        .one()
    )

    queries_today = db.scalar(select(User.query_count).where(
        User.id == user_id, User.query_day == datetime.now(timezone.utc).date()
    ))

    return {
        "documents_used": int(doc_count or 0),
        "documents_limit": USER_DOCUMENT_LIMIT,
        "storage_bytes_used": int(storage_used or 0),
        "storage_bytes_limit": USER_STORAGE_LIMIT_BYTES,
        "queries_today": int(queries_today or 0),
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

def reserve_generation(db: Session, user_id: int) -> None:
    """Charge once before inference, including regenerations and interrupted streams."""
    today = datetime.now(timezone.utc).date()
    used = case((User.query_day == today, User.query_count), else_=0)
    with db.begin():
        result = db.execute(
            update(User).where(User.id == user_id, used < USER_DAILY_QUERY_LIMIT)
            .values(query_day=today, query_count=used + 1)
            .execution_options(synchronize_session=False)
        )
        if result.rowcount != 1:
            raise HTTPException(429, "Daily query limit reached. Please try again tomorrow.")
