from sqlalchemy import Index, Column, Integer, String, DateTime, ForeignKey
from sqlalchemy import JSON
from sqlalchemy.orm import deferred, relationship
from sqlalchemy.sql import func

from app.core.database import Base


class Document(Base):
    __tablename__ = "documents"

    __table_args__ = (
        Index("ix_documents_user_uploaded", "user_id", "uploaded_at", "id"),
        Index("ix_documents_user_status", "user_id", "status"),
        {"sqlite_autoincrement": True},
    )

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    filename = Column(String, nullable=False)
    filepath = Column(String, nullable=False)
    file_size = Column(Integer, nullable=True, default=0)
    page_count = Column(Integer, nullable=True, default=0)
    vector_collection_id = Column(String, nullable=True)
    status = Column(String, default="indexed")
    index_owner = Column(String(32), nullable=True)
    index_heartbeat = Column(DateTime(timezone=True), nullable=True)
    index_key = Column(String, nullable=True)
    retired_vector_ids = deferred(Column(JSON(none_as_null=True), nullable=True))
    folder = Column(String, nullable=True)
    uploaded_at = Column(
        DateTime(timezone=True),
        server_default=func.now(),
    )

    user = relationship("User", back_populates="documents")
