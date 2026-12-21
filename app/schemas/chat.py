from datetime import datetime
from pydantic import BaseModel, ConfigDict, field_validator


class CitationSource(BaseModel):
    document_id: int | None = None
    filename: str
    page: int | None = None
    content: str


class ChatRequest(BaseModel):
    message: str
    conversation_id: int | None = None
    document_id: int | None = None
    folder: str | None = None

    @field_validator("message")
    @classmethod
    def validate_message(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        return cleaned


class RegenerateRequest(BaseModel):
    document_id: int | None = None
    folder: str | None = None


class ChatResponse(BaseModel):
    response: str
    conversation_id: int
    title: str | None = None
    sources: list[CitationSource] = []


class MessageResponse(BaseModel):
    id: int
    role: str
    content: str
    sources: list[CitationSource] | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ConversationResponse(BaseModel):
    id: int
    title: str | None = None
    created_at: datetime
    updated_at: datetime
    message_count: int = 0
    last_message_preview: str | None = None

    model_config = ConfigDict(from_attributes=True)


class ConversationDetailResponse(BaseModel):
    scope_document_id: int | None = None
    scope_folder: str | None = None
    id: int
    title: str | None = None
    share_token: str | None = None
    created_at: datetime
    updated_at: datetime
    messages: list[MessageResponse] = []

    model_config = ConfigDict(from_attributes=True)


class ShareLinkResponse(BaseModel):
    conversation_id: int
    share_token: str
    share_path: str


class SharedCitation(BaseModel):
    filename: str
    page: int | None = None


class SharedMessage(BaseModel):
    id: int
    role: str
    content: str
    sources: list[SharedCitation] | None = None
    created_at: datetime


class SharedConversationResponse(BaseModel):
    title: str
    created_at: datetime
    messages: list[SharedMessage] = []


class ConversationUpdateTitle(BaseModel):
    title: str

    @field_validator("title")
    @classmethod
    def validate_title(cls, v: str) -> str:
        cleaned = v.strip()
        if not cleaned:
            raise ValueError("Title cannot be empty.")
        return cleaned[:200]
