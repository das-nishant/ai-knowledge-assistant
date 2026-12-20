from sqlalchemy import Date, Boolean, Column, Integer, String, DateTime, false
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func

from app.core.database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    email = Column(String, unique=True, index=True, nullable=False)
    session_version = Column(Integer, nullable=False, server_default="0")
    query_day = Column(Date, nullable=True)
    query_count = Column(Integer, nullable=False, server_default="0")
    is_verified = Column(Boolean, nullable=False, server_default=false(), default=False)
    hashed_password = Column(String, nullable=False)
    created_at = Column(
        DateTime(timezone=True),
        server_default=func.now()
    )

    documents = relationship(
        "Document",
        back_populates="user",
        cascade="all, delete-orphan"
    )
    conversations = relationship(
        "Conversation",
        back_populates="user",
        cascade="all, delete-orphan"
    )
