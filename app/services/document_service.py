"""Document aggregates and index management."""
from uuid import uuid4

from app.core.events import failure
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.models.document import Document
from app.rag.vectorstore import remove_retired_vectors
from app.schemas.document import DocumentStats


def get_stats(db: Session, user_id: int) -> DocumentStats:
    count, size, pages, indexed = db.query(
        func.count(Document.id), func.sum(Document.file_size), func.sum(Document.page_count),
        func.sum(case((Document.status == "indexed", 1), else_=0)),
    ).filter(Document.user_id == user_id).one()
    return DocumentStats(total_documents=count, total_file_size_bytes=size or 0,
                         total_pages=pages or 0, indexed_count=indexed or 0)


class StaleIndex(Exception):
    """The snapshot no longer refers to the current document version."""


def release_for_indexing(db: Session, doc: Document):
    """Keep the loaded scalar values without lazy reads during preparation."""
    db.expunge(doc)
    db.rollback()


def publish_index(db: Session, doc: Document, pages: list, prepare):
    """Prepare without a transaction, then serialize only the final write."""
    key = uuid4().hex
    retired = []
    document_id = doc.id
    write = prepare(
        file_path=doc.filepath, user_id=doc.user_id, document_id=document_id,
        filename=doc.filename, documents=pages, expected_collection=doc.vector_collection_id,
        index_key=key, retire_after_commit=retired,
    )
    # Claim this exact version before any vector mutation. A conditional
    # UPDATE takes a write lock even on SQLite, where FOR UPDATE is ignored.
    changed = db.query(Document).filter_by(
        id=document_id, user_id=doc.user_id, filepath=doc.filepath,
        status=doc.status, index_key=doc.index_key, index_owner=doc.index_owner,
        vector_collection_id=doc.vector_collection_id,
    ).update({Document.index_key: key}, synchronize_session=False)
    if not changed:
        db.rollback()
        raise StaleIndex
    doc = db.get(Document, document_id)
    store = write()
    doc.vector_collection_id = doc.vector_collection_id or str(store._collection.id)
    doc.index_owner = None
    doc.index_heartbeat = None
    doc.status = "indexed"
    doc.page_count = len(pages)
    # Each publication captures all existing IDs, including earlier failed cleanup.
    doc.retired_vector_ids = retired or None
    db.commit()
    if retired:
        cleanup_retired(db, document_id)
    return doc


def cleanup_retired(db: Session, document_id: int):
    try:
        job = db.query(
            Document.user_id, Document.vector_collection_id, Document.index_key,
            Document.retired_vector_ids,
        ).filter_by(id=document_id, status="indexed").first()
        db.rollback()  # No SQL transaction during external storage calls.
        if not job or not job.retired_vector_ids:
            return
        remove_retired_vectors(document_id, job.user_id, job.vector_collection_id,
                               job.index_key, job.retired_vector_ids)
        # A newer publication owns its own cleanup list.
        db.query(Document).filter_by(id=document_id, index_key=job.index_key).update(
            {Document.retired_vector_ids: None}, synchronize_session=False)
        db.commit()
    except Exception as exc:
        db.rollback()
        failure("inactive_index_cleanup_failed", exc, document_id)
