import unicodedata
from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, field_validator


def _check_new_password(value: str) -> str:
    # Normalize only for screening. The exact input is hashed and verified.
    normalized = unicodedata.normalize("NFKC", value).casefold()
    compact = "".join(ch for ch in normalized if ch.isalnum())
    common = {"password", "letmein", "iloveyou", "qwerty", "qwertyuiop",
              "administrator", "changeme", "welcome", "aiknowledgeassistant",
              "correcthorsebatterystaple", "thisismypassword", "thisisapassword"}
    stripped = normalized.strip()
    repetitive = any(
        stripped[n:] == stripped[:-n]
        for n in range(1, len(stripped) // 2 + 1)
    )
    sequence = len(compact) >= 15 and any(
        compact in pattern for pattern in ("1234567890" * 2, "0987654321" * 2,
                                            "qwertyuiopasdfghjklzxcvbnm", "abcdefghijklmnopqrstuvwxyz")
    )
    if len(value.strip()) < 15 or repetitive or sequence or compact.rstrip("0123456789") in common:
        raise ValueError("Choose a less predictable password with at least 15 characters.")
    return value


NewPassword = Annotated[str, Field(min_length=15, max_length=128), AfterValidator(_check_new_password)]


def _validate_non_empty_name(value: str) -> str:
    cleaned = value.strip()
    if len(cleaned) < 2:
        raise ValueError("Name must be at least 2 non-whitespace characters.")
    return cleaned


class UserRegister(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)
    email: EmailStr
    password: NewPassword

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return _validate_non_empty_name(v)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: int
    name: str
    email: EmailStr
    is_verified: bool = False
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class BrowserSessionResponse(BaseModel):
    session_id: str
    user: UserResponse


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: NewPassword


class UpdateProfileRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=100)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v: str) -> str:
        return _validate_non_empty_name(v)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(..., min_length=10)
    new_password: NewPassword


class VerifyEmailRequest(BaseModel):
    token: str = Field(..., min_length=10)


class UserUsageResponse(BaseModel):
    documents_used: int
    documents_limit: int
    storage_bytes_used: int
    storage_bytes_limit: int
    queries_today: int
    queries_daily_limit: int
