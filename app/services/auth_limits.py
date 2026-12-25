"""Shared fixed windows starting with the first request for each bucket."""
import hmac
import os
from time import time

from fastapi import HTTPException, Request
from sqlalchemy import case, delete, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.core import database
from app.core.config import SECRET_KEY
from app.models.auth_limit import AuthLimit


def _positive(name, default):
    value = int(os.getenv(name, str(default)))
    if value < 1:
        raise ValueError(f"{name} must be positive")
    return value


WINDOW = _positive("AUTH_WINDOW_SECONDS", 300)
LIMITS = {
    action: (_positive(f"AUTH_{action.upper()}_IP_LIMIT", ip),
             _positive(f"AUTH_{action.upper()}_EMAIL_LIMIT", email))
    for action, ip, email in [
        ("login", 60, 10), ("register", 30, 5), ("forgot", 20, 3), ("resend", 20, 3)
    ]
}


def enforce(db: Session, request: Request, action: str, email: str):
    # Use the ASGI peer address. Forwarded headers belong to the trusted proxy layer.
    host = request.client.host if request.client else "unknown"
    subjects = (("ip", host), ("email", email.strip().lower()))
    table = AuthLimit.__table__
    insert = pg_insert if db.get_bind().dialect.name == "postgresql" else sqlite_insert
    now = int(time())
    expired = table.c.expires <= now
    # Commit before authentication so a 401 or failed delivery still counts.
    with db.begin():
        for (kind, value), limit in zip(subjects, LIMITS[action]):
            key = hmac.digest(SECRET_KEY.encode(), f"{action}:{kind}:{value}".encode(), "sha256").hex()
            stmt = insert(table).values(bucket=key, attempts=1, expires=now + WINDOW)
            result = db.execute(stmt.on_conflict_do_update(
                index_elements=[table.c.bucket],
                set_={
                    "attempts": case((expired, 1), else_=table.c.attempts + 1),
                    "expires": case((expired, now + WINDOW), else_=table.c.expires),
                },
                where=or_(expired, table.c.attempts < limit),
            ))
            if not result.rowcount:
                until = db.scalar(select(table.c.expires).where(table.c.bucket == key))
                break
        else:
            return
    raise HTTPException(429, "Too many requests. Please try again later.",
                        headers={"Retry-After": str(max(1, until - now))})


def prune_expired(cursor=0):
    with database.SessionLocal.begin() as db:
        db.execute(delete(AuthLimit).where(AuthLimit.expires <= int(time())))
    return 0
