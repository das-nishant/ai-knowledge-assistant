import secrets
from app.api.deps import get_ai_user
from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.api.pagination import Pagination
from app.api.deps import get_current_user
from app.models import Conversation, User
from app.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationResponse,
    ConversationDetailResponse,
    ConversationUpdateTitle,
    MessageResponse,
    CitationSource,
    RegenerateRequest,
    ShareLinkResponse,
    SharedConversationResponse,
    SharedMessage,
)
from app.services.chat_service import (
    generate_response,
    regenerate_last_response,
    stream_regenerate_last_response,
    stream_response,
)
from app.services.usage_service import enforce_query_quota
from app.repositories.conversation_repository import (
    conversations_query,
    get_conversation,
    update_conversation_title,
    delete_conversation,
    delete_all_conversations_by_user,
)
from app.repositories.message_repository import (
    messages_query,
    get_conversation_message_stats,
)

router = APIRouter(tags=["Chat"])


def _format_sources(raw_sources: list[dict] | None) -> list[CitationSource]:
    if not raw_sources:
        return []
    return [
        CitationSource(
            document_id=s.get("document_id"),
            filename=s["filename"],
            page=s.get("page"),
            content=s["content"],
        )
        for s in raw_sources
    ]


def _format_preview(text: str | None) -> str | None:
    if text and len(text) > 60:
        return text[:60] + "..."
    return text


@router.post("/chat", response_model=ChatResponse)
def chat(
    request: ChatRequest,
    current_user: User = Depends(get_ai_user),
    db: Session = Depends(get_db),
):
    enforce_query_quota(db, current_user.id)
    result = generate_response(
        db=db,
        message=request.message,
        user_id=current_user.id,
        conversation_id=request.conversation_id,
        document_id=request.document_id,
        folder=request.folder,
        use_saved_scope=request.model_fields_set.isdisjoint({"folder", "document_id"}),
    )

    return ChatResponse(
        response=result["response"],
        conversation_id=result["conversation_id"],
        title=result["title"],
        sources=_format_sources(result["sources"]),
    )


@router.post("/chat/stream")
def chat_stream(
    request: ChatRequest,
    current_user: User = Depends(get_ai_user),
    db: Session = Depends(get_db),
):
    enforce_query_quota(db, current_user.id)
    generator = stream_response(
        db=db,
        message=request.message,
        user_id=current_user.id,
        conversation_id=request.conversation_id,
        document_id=request.document_id,
        folder=request.folder,
        use_saved_scope=request.model_fields_set.isdisjoint({"folder", "document_id"}),
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/conversations/{conversation_id}/regenerate", response_model=ChatResponse)
def regenerate_conversation_reply(
    conversation_id: int,
    body: RegenerateRequest | None = None,
    current_user: User = Depends(get_ai_user),
    db: Session = Depends(get_db),
):
    enforce_query_quota(db, current_user.id)
    try:
        result = regenerate_last_response(
            db=db,
            user_id=current_user.id,
            conversation_id=conversation_id,
            document_id=body.document_id if body else None,
            folder=body.folder if body else None,
            use_saved_scope=body is None or not body.model_fields_set,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    return ChatResponse(
        response=result["response"],
        conversation_id=result["conversation_id"],
        title=result["title"],
        sources=_format_sources(result["sources"]),
    )


@router.post("/conversations/{conversation_id}/regenerate/stream")
def regenerate_conversation_reply_stream(
    conversation_id: int,
    body: RegenerateRequest | None = None,
    current_user: User = Depends(get_ai_user),
    db: Session = Depends(get_db),
):
    enforce_query_quota(db, current_user.id)
    try:
        generator = stream_regenerate_last_response(
            db=db,
            user_id=current_user.id,
            conversation_id=conversation_id,
            document_id=body.document_id if body else None,
            folder=body.folder if body else None,
            use_saved_scope=body is None or not body.model_fields_set,
        )
    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )

    if generator is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/conversations", response_model=list[ConversationResponse])
def list_conversations(
    page: Pagination = Depends(),
    search: str | None = Query(None, max_length=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conversations = page.fetch(conversations_query(db, current_user.id, search))
    conv_ids = [conv.id for conv in conversations]
    stats_map = get_conversation_message_stats(db=db, conversation_ids=conv_ids)

    results = []
    for conv in conversations:
        msg_count, last_msg = stats_map.get(conv.id, (0, None))
        results.append(
            ConversationResponse(
                id=conv.id,
                title=conv.title or "New Conversation",
                created_at=conv.created_at,
                updated_at=conv.updated_at,
                message_count=msg_count,
                last_message_preview=_format_preview(last_msg),
            )
        )
    return results


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
def get_conversation_detail(
    conversation_id: int,
    page: Pagination = Depends(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = get_conversation(db=db, conversation_id=conversation_id, user_id=current_user.id)
    if not conv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )

    msgs = page.fetch(messages_query(db, conv.id))[::-1]
    formatted_msgs = []
    for m in msgs:
        sources = _format_sources(m.sources) if isinstance(m.sources, list) else None
        formatted_msgs.append(
            MessageResponse(
                id=m.id,
                role=m.role,
                content=m.content,
                sources=sources,
                created_at=m.created_at,
            )
        )

    return ConversationDetailResponse(
        scope_document_id=conv.scope_document_id,
        scope_folder=conv.scope_folder,
        id=conv.id,
        title=conv.title or "New Conversation",
        share_token=conv.share_token if conv.share_snapshot else None,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=formatted_msgs,
    )


@router.patch("/conversations/{conversation_id}", response_model=ConversationResponse)
def rename_conversation(
    conversation_id: int,
    body: ConversationUpdateTitle,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = update_conversation_title(
        db=db,
        conversation_id=conversation_id,
        title=body.title,
        user_id=current_user.id,
    )
    if not conv:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
    count, last_msg = get_conversation_message_stats(db, [conv.id])[conv.id]
    return ConversationResponse(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        message_count=count,
        last_message_preview=_format_preview(last_msg),
    )


@router.delete("/conversations/{conversation_id}")
def remove_conversation(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    success = delete_conversation(db=db, conversation_id=conversation_id, user_id=current_user.id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found",
        )
    return {"message": "Conversation deleted successfully", "conversation_id": conversation_id}


@router.delete("/conversations")
def clear_all_conversations(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    count = delete_all_conversations_by_user(db=db, user_id=current_user.id)
    return {"message": f"Successfully deleted {count} conversations", "deleted_count": count}


def _public_snapshot(db: Session, conv: Conversation) -> SharedConversationResponse:
    msgs = messages_query(db, conv.id).all()[::-1]
    # Number same-name files by first appearance within this public snapshot.
    # The database IDs and private excerpts must stay out of shared metadata.
    aliases: dict[str, dict[int | None, int]] = {}
    for message in msgs:
        if isinstance(message.sources, list):
            for source in message.sources:
                files = aliases.setdefault(source["filename"], {})
                files.setdefault(source.get("document_id"), len(files) + 1)

    def public_source(source):
        name = source["filename"]
        files = aliases[name]
        if len(files) > 1:
            name = f"File {files[source.get('document_id')]} · {name}"
        return {"filename": name, "page": source.get("page")}

    formatted_msgs = [
        SharedMessage(
            id=m.id,
            role=m.role,
            content=m.content,
            sources=[public_source(s) for s in m.sources] if isinstance(m.sources, list) else None,
            created_at=m.created_at,
        )
        for m in msgs
    ]
    return SharedConversationResponse(
        title=conv.title or "Shared Conversation",
        created_at=conv.created_at,
        messages=formatted_msgs,
    )


@router.post("/conversations/{conversation_id}/share", response_model=ShareLinkResponse)
def create_share_link(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = get_conversation(db=db, conversation_id=conversation_id, user_id=current_user.id, lock=True)
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    if not conv.share_token or not conv.share_snapshot:
        conv.share_snapshot = _public_snapshot(db, conv).model_dump(mode="json")
        conv.share_token = secrets.token_urlsafe(16)
        db.commit()
        db.refresh(conv)

    return ShareLinkResponse(
        conversation_id=conv.id,
        share_token=conv.share_token,
        share_path=f"/share/{conv.share_token}",
    )


@router.delete("/conversations/{conversation_id}/share")
def revoke_share_link(
    conversation_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    conv = get_conversation(db=db, conversation_id=conversation_id, user_id=current_user.id, lock=True)
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found")

    conv.share_snapshot = None
    conv.share_token = None
    db.commit()
    return {"message": "Share link revoked"}


@router.get("/shared/{share_token}", response_model=SharedConversationResponse)
def get_shared_conversation(
    share_token: str,
    response: Response,
    db: Session = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    conv = db.query(Conversation).filter(Conversation.share_token == share_token).first()
    if not conv:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Shared conversation not found or link revoked")

    # Legacy links have no trustworthy boundary for the originally shared messages.
    if not conv.share_snapshot:
        raise HTTPException(410, "This link has expired. Ask the owner for a new snapshot.")
    return SharedConversationResponse.model_validate(conv.share_snapshot)
