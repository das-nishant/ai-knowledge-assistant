from sqlalchemy import BigInteger, Column, Integer, String

from app.core.database import Base


class AuthLimit(Base):
    __tablename__ = "auth_limits"

    bucket = Column(String(64), primary_key=True)
    attempts = Column(Integer, nullable=False)
    expires = Column(BigInteger, nullable=False, index=True)
