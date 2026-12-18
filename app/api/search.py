from datetime import datetime
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models import Conversation, Document, Message, User

router = APIRouter(tags=["Search"])


class DocumentSearchHit(BaseModel):
    id: int
    filename: str
    folder: str | None = None
    status: str
    page_count: int


class ConversationSearchHit(BaseModel):
    id: int
    title: str
    updated_at: datetime


class MessageSearchHit(BaseModel):
    id: int
    conversation_id: int
    conversation_title: str
    role: str
    snippet: str
    created_at: datetime


class GlobalSearchResponse(BaseModel):
    documents: list[DocumentSearchHit]
    conversations: list[ConversationSearchHit]
    messages: list[MessageSearchHit]


def _make_snippet(text: str, query: str, max_len: int = 140) -> str:
    compact = " ".join((text or "").split())
    if len(compact) <= max_len:
        return compact
    idx = compact.lower().find(query.lower())
    if idx == -1:
        return compact[:max_len] + "..."
    start = max(0, idx - 45)
    end = min(len(compact), start + max_len)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(compact) else ""
    return f"{prefix}{compact[start:end]}{suffix}"


@router.get("/search", response_model=GlobalSearchResponse)
def global_search(
    q: str = Query(..., min_length=1, max_length=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    term = q.strip()
    if not term:
        return GlobalSearchResponse(documents=[], conversations=[], messages=[])

    docs = (
        db.query(Document)
        .filter(
            Document.user_id == current_user.id,
            Document.status != "deleting",
            or_(
                Document.filename.icontains(term, autoescape=True),
                Document.folder.icontains(term, autoescape=True),
            ),
        )
        .order_by(Document.uploaded_at.desc(), Document.id.desc())
        .limit(6)
        .all()
    )

    convs = (
        db.query(Conversation)
        .filter(
            Conversation.user_id == current_user.id,
            Conversation.title.icontains(term, autoescape=True),
        )
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(6)
        .all()
    )

    msg_rows = (
        db.query(Message, Conversation.title)
        .join(Conversation, Message.conversation_id == Conversation.id)
        .filter(
            Conversation.user_id == current_user.id,
            Message.content.icontains(term, autoescape=True),
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(8)
        .all()
    )

    return GlobalSearchResponse(
        documents=[
            DocumentSearchHit(
                id=d.id,
                filename=d.filename,
                folder=d.folder,
                status=d.status,
                page_count=d.page_count or 0,
            )
            for d in docs
        ],
        conversations=[
            ConversationSearchHit(
                id=c.id,
                title=c.title or "New Conversation",
                updated_at=c.updated_at,
            )
            for c in convs
        ],
        messages=[
            MessageSearchHit(
                id=msg.id,
                conversation_id=msg.conversation_id,
                conversation_title=conv_title or "New Conversation",
                role=msg.role,
                snippet=_make_snippet(msg.content, term),
                created_at=msg.created_at,
            )
            for msg, conv_title in msg_rows
        ],
    )
