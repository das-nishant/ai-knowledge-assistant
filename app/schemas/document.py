from datetime import datetime
from pydantic import BaseModel, ConfigDict


class DocumentResponse(BaseModel):
    id: int
    filename: str
    file_size: int
    page_count: int
    status: str
    folder: str | None = None
    uploaded_at: datetime

    model_config = ConfigDict(from_attributes=True)


class DocumentStats(BaseModel):
    total_documents: int
    total_file_size_bytes: int
    total_pages: int
    indexed_count: int


class DocumentSummaryResponse(BaseModel):
    document_id: int
    filename: str
    summary: str


class DocumentUrlRequest(BaseModel):
    url: str
    folder: str | None = None


class DocumentFolderUpdate(BaseModel):
    folder: str | None = None
