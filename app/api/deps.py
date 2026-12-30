from fastapi import Depends, HTTPException, Request, status
from app.core.browser_session import cookie_claims, HEADER
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.config import REQUIRE_VERIFIED_EMAIL
from app.core.security import decode_access_token
from app.repositories.user_repository import get_user_by_id
from app.models.user import User

bearer_scheme = HTTPBearer(
    bearerFormat="JWT",
    description="Run POST /auth/login with JSON first. Paste only the access_token value, without quotes or the Bearer prefix.",
    auto_error=False,
)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if credentials:
        payload = decode_access_token(credentials.credentials)
        if payload and "session_id" in payload:
            raise HTTPException(401, "Invalid bearer token")
    elif HEADER in request.headers and "authorization" not in request.headers:
        payload = cookie_claims(request)
    else:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token missing",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    if not payload or "sub" not in payload or payload.get("purpose") not in (None, "access"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    try:
        user_id = int(payload["sub"])
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token payload",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = get_user_by_id(db, user_id=user_id)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    # Existing tokens predate the claim and remain valid until the first rotation.
    if payload.get("version", 0) != user.session_version:
        raise HTTPException(401, "Session expired", headers={"WWW-Authenticate": "Bearer"})
    return user


def get_ai_user(user: User = Depends(get_current_user)) -> User:
    if REQUIRE_VERIFIED_EMAIL and not user.is_verified:
        raise HTTPException(403, "Verify your email in Settings before using AI or adding documents.")
    return user
