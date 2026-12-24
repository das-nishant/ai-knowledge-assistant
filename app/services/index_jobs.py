"""Short transactions for ownership of durable processing rows."""
from contextlib import contextmanager
from datetime import timedelta
from threading import Event, Thread
from uuid import uuid4

from sqlalchemy import func, or_, select

from app.core.events import failure
from app.models.document import Document

LEASE = timedelta(minutes=5)
RENEW_SECONDS = 60


def available(db):
    # Use the database clock so application clock skew cannot steal a job.
    cutoff = db.scalar(select(func.now())) - LEASE
    return or_(Document.index_heartbeat.is_(None), Document.index_heartbeat < cutoff)


def claim(db, document_id, user_id, filepath):
    eligible = db.query(Document).filter_by(
        id=document_id, user_id=user_id, filepath=filepath, status="processing"
    ).filter(available(db))
    doc = eligible.with_for_update(skip_locked=True).first()
    if doc is None:
        db.rollback()
        return None
    token = uuid4().hex
    # Repeat eligibility on UPDATE for SQLite, which ignores FOR UPDATE.
    if not eligible.update({Document.index_owner: token, Document.index_heartbeat: func.now()},
                           synchronize_session=False):
        db.rollback()
        return None
    db.refresh(doc)
    db.expunge(doc)
    db.commit()
    return doc


def owned(db, doc):
    return db.query(Document).filter_by(
        id=doc.id, status="processing", index_owner=doc.index_owner
    )


def renew(sessions, doc):
    with sessions.begin() as db:
        return owned(db, doc).update({Document.index_heartbeat: func.now()}) == 1


def release(db, doc, failed_pages=None):
    values = {Document.index_owner: None, Document.index_heartbeat: None}
    if failed_pages is not None:
        values.update({Document.status: "failed", Document.page_count: failed_pages})
    owned(db, doc).update(values)
    db.commit()


@contextmanager
def heartbeat(sessions, doc):
    stop = Event()

    def refresh():
        while not stop.wait(RENEW_SECONDS):
            try:
                if not renew(sessions, doc):
                    return
            except Exception as exc:
                failure("index_renewal_failed", exc, doc.id)

    thread = Thread(target=refresh, daemon=True, name="index-heartbeat")
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=1)
