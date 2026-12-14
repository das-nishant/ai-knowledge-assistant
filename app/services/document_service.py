"""Document aggregates and index management."""
from uuid import uuid4

from app.core.events import failure
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.models.document import Document
from app.schemas.document import DocumentStats


def get_stats(db: Session, user_id: int) -> DocumentStats:
    count, size, pages, indexed = db.query(
        func.count(Document.id), func.sum(Document.file_size), func.sum(Document.page_count),
        func.sum(case((Document.status == "indexed", 1), else_=0)),
    ).filter(Document.user_id == user_id).one()
    return DocumentStats(total_documents=count, total_file_size_bytes=size or 0,
                         total_pages=pages or 0, indexed_count=indexed or 0)


def publish_index(db: Session, doc: Document, pages: list, build):
    """Publish while holding the document row lock. Retire only known old IDs."""
    key = uuid4().hex
    retired = []
    document_id = doc.id
    store = build(
        file_path=doc.filepath, user_id=doc.user_id, document_id=document_id,
        filename=doc.filename, documents=pages, expected_collection=doc.vector_collection_id,
        index_key=key, retire_after_commit=retired,
    )
    doc.vector_collection_id = doc.vector_collection_id or str(store._collection.id)
    doc.index_key = key
    doc.status = "indexed"
    doc.page_count = len(pages)
    # Never delete the previous vectors until the new key has committed.
    db.commit()
    if retired:
        try:
            store.delete(ids=retired)
        except Exception as exc:
            failure("inactive_index_cleanup_failed", exc, document_id)
    return doc
