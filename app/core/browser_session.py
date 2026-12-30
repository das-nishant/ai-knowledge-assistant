"""Browser sessions require both an HttpOnly cookie and a matching custom header."""
from secrets import token_urlsafe

from fastapi import HTTPException, Request, Response

from app.core.config import ENVIRONMENT
from app.core.security import create_access_token, decode_access_token


SECURE = ENVIRONMENT.strip() == "production"
COOKIE = "__Host-assistant" if SECURE else "assistant_session"
HEADER = "X-Session-ID"


def issue_session(request: Request, response: Response, user_id: int, version: int):
    claims = {"sub": str(user_id), "version": version}
    response.headers["Cache-Control"] = "no-store"
    if HEADER not in request.headers:
        return {"access_token": create_access_token(claims)}

    session_id = token_urlsafe(32)
    token = create_access_token({**claims, "session_id": session_id})
    response.set_cookie(COOKIE, token, httponly=True, secure=SECURE,
                        samesite="none" if SECURE else "lax", path="/")
    return {"session_id": session_id}


def cookie_claims(request: Request):
    session_id = request.headers.get(HEADER)
    token = request.cookies.get(COOKIE)
    claims = decode_access_token(token) if token and session_id else None
    if not claims or claims.get("session_id") != session_id:
        raise HTTPException(401, "Authentication token missing or expired",
                            headers={"WWW-Authenticate": "Bearer"})
    return claims


def clear_cookie(request: Request, response: Response):
    cookie_claims(request)
    response.delete_cookie(COOKIE, path="/", httponly=True, secure=SECURE,
                           samesite="none" if SECURE else "lax")
