from datetime import datetime, timezone
from sqlalchemy.orm import Session, load_only, selectinload
from app.models.conversation import Conversation
from app.models.message import Message


def create_conversation(
    db: Session,
    user_id: int,
    title: str | None = "New Conversation",
) -> Conversation:
    conversation = Conversation(user_id=user_id, title=title)
    db.add(conversation)
    db.flush()
    return conversation


def get_conversation(
    db: Session,
    conversation_id: int,
    user_id: int | None = None,
    *, lock: bool = False,
) -> Conversation | None:
    query = db.query(Conversation).filter(Conversation.id == conversation_id)
    if user_id is not None:
        query = query.filter(Conversation.user_id == user_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def conversations_query(db: Session, user_id: int, search: str | None = None):
    query = db.query(Conversation).filter_by(user_id=user_id)
    if search:
        query = query.filter(Conversation.title.icontains(search, autoescape=True))
    return query.order_by(Conversation.updated_at.desc(), Conversation.id.desc())


def touch_conversation(
    db: Session, conversation: Conversation, *, document_id: int | None, folder: str | None
) -> Conversation:
    conversation.scope_document_id = document_id
    conversation.scope_folder = folder.strip() if folder else None
    conversation.updated_at = datetime.now(timezone.utc)
    db.flush()
    return conversation


def update_conversation_title(
    db: Session,
    conversation_id: int,
    title: str,
    user_id: int | None = None,
) -> Conversation | None:
    conv = get_conversation(db, conversation_id, user_id)
    if conv:
        conv.title = title
        db.commit()
        db.refresh(conv)
    return conv


def delete_conversation(
    db: Session,
    conversation_id: int,
    user_id: int | None = None,
) -> bool:
    conv = get_conversation(db, conversation_id, user_id)
    if conv:
        db.delete(conv)
        db.commit()
        return True
    return False


def delete_all_conversations_by_user(db: Session, user_id: int) -> int:
    # Batch child lookups while preserving ORM cascades on SQLite and legacy
    # databases. Deletion needs neither share snapshots nor message contents.
    convs = db.query(Conversation).filter(Conversation.user_id == user_id).options(
        load_only(Conversation.id, Conversation.user_id),
        selectinload(Conversation.messages).load_only(Message.id, Message.conversation_id),
    ).all()
    count = len(convs)
    for conv in convs:
        db.delete(conv)
    if count:
        db.commit()
    return count
