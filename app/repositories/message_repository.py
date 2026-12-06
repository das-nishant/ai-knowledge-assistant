from sqlalchemy import func
from sqlalchemy.orm import Session
from app.models.message import Message


def save_message(
    db: Session,
    conversation_id: int,
    role: str,
    content: str,
    sources: list[dict] | None = None,
) -> Message:
    message = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        sources=sources,
    )

    db.add(message)
    db.commit()
    db.refresh(message)

    return message


def get_messages(db: Session, conversation_id: int):
    return (
        db.query(Message)
        .filter(Message.conversation_id == conversation_id)
        .order_by(Message.created_at.asc(), Message.id.asc())
        .all()
    )


def delete_message(db: Session, message: Message) -> None:
    db.delete(message)
    db.commit()


def get_conversation_message_stats(
    db: Session,
    conversation_ids: list[int],
) -> dict[int, tuple[int, str | None]]:
    """Return {conversation_id: (message_count, latest_message_content)} in two batched queries."""
    if not conversation_ids:
        return {}

    counts = dict(
        db.query(Message.conversation_id, func.count(Message.id))
        .filter(Message.conversation_id.in_(conversation_ids))
        .group_by(Message.conversation_id)
        .all()
    )

    latest_ids_subq = (
        db.query(func.max(Message.id).label("max_id"))
        .filter(Message.conversation_id.in_(conversation_ids))
        .group_by(Message.conversation_id)
        .subquery()
    )

    latest_msgs = dict(
        db.query(Message.conversation_id, Message.content)
        .filter(Message.id.in_(db.query(latest_ids_subq.c.max_id)))
        .all()
    )

    return {
        conv_id: (counts.get(conv_id, 0), latest_msgs.get(conv_id))
        for conv_id in conversation_ids
    }
