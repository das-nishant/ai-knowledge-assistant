from sqlalchemy.orm import Session
from app.models.document import Document


def create_document(
    db: Session,
    filename: str,
    filepath: str,
    user_id: int | None = None,
    file_size: int = 0,
    page_count: int = 0,
    status: str = "indexed",
    vector_collection_id: str | None = None,
    folder: str | None = None,
) -> Document:
    document = Document(
        filename=filename,
        filepath=filepath,
        user_id=user_id,
        file_size=file_size,
        page_count=page_count,
        status=status,
        vector_collection_id=vector_collection_id,
        folder=folder,
    )

    db.add(document)
    # The upload handler owns the transaction and file cleanup.
    db.flush()

    return document


def documents_query(
    db: Session,
    user_id: int | None = None,
    search: str | None = None,
    folder: str | None = None,
):
    query = db.query(Document)
    if user_id is not None:
        query = query.filter(Document.user_id == user_id)
    if search:
        query = query.filter(Document.filename.icontains(search, autoescape=True))
    if folder:
        query = query.filter(Document.folder == folder)
    return query.order_by(Document.uploaded_at.desc(), Document.id.desc())


def get_document_by_id(db: Session, document_id: int, user_id: int | None = None, *, lock: bool = False) -> Document | None:
    query = db.query(Document).filter(Document.id == document_id)
    if user_id is not None:
        query = query.filter(Document.user_id == user_id)
    if lock:
        query = query.with_for_update()
    return query.first()


def delete_document(db: Session, document_id: int, user_id: int | None = None) -> bool:
    doc = get_document_by_id(db, document_id, user_id)
    if doc:
        db.delete(doc)
        db.commit()
        return True
    return False
