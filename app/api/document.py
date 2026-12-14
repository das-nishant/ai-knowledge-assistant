from datetime import datetime, timedelta, timezone
import logging
import os
from pathlib import Path
from uuid import uuid4
from starlette.concurrency import run_in_threadpool
from fastapi import APIRouter, UploadFile, File, Depends, HTTPException, Query, status, BackgroundTasks
from sqlalchemy.orm import Session
from langchain_groq import ChatGroq

from app.core.events import failure
from app.core.config import (
    GROQ_API_KEY,
    GROQ_MODEL,
    MAX_UPLOAD_SIZE_BYTES,
    UPLOAD_DIR,
)
from app.core.database import get_db, SessionLocal
from app.api.deps import get_current_user
from app.models.user import User
from app.models.document import Document
from app.rag.loader import load_pdf, extract_summary_sample
from app.rag.vectorstore import (
    collection_available, create_vectorstore, delete_document_vectors, legacy_collection_id, upload_collection_id,
)
from app.repositories.document_repository import (
    create_document,
    get_documents_by_user,
    get_document_by_id,
    delete_document,
    update_document_status,
)
from app.schemas.document import DocumentResponse, DocumentStats, DocumentSummaryResponse

router = APIRouter(
    prefix="/documents",
    tags=["Documents"],
)

CHUNK_READ_SIZE = 1024 * 1024  # 1 MB


def process_indexing_background(
    file_path: str,
    user_id: int,
    document_id: int,
    filename: str,
    *, recovery: bool = False,
):
    """Background task to parse PDF and index vectors into ChromaDB without blocking HTTP upload."""
    db = SessionLocal()
    page_count = 0
    try:
        # Serialize with delete and reindex, including jobs queued before deletion.
        doc = db.query(Document).filter_by(
            id=document_id, user_id=user_id, status="processing"
        ).with_for_update(skip_locked=recovery).first()
        if not doc or doc.status != "processing":
            return
        if recovery:
            # Missing mounts and transient IO failures are retryable. Never
            # initialize a replacement collection or expose storage paths.
            try:
                if not doc.vector_collection_id:
                    raise ValueError("Unbound collection")
                if not Path(doc.filepath).is_file():
                    raise FileNotFoundError
                if not collection_available(doc.vector_collection_id):
                    raise ConnectionError
            except (OSError, ValueError) as exc:
                failure("index_recovery_deferred", exc, document_id)
                return
        pdf_docs = load_pdf(file_path)
        page_count = len(pdf_docs) if pdf_docs else 0
        create_vectorstore(
            file_path=file_path,
            user_id=user_id,
            document_id=document_id,
            filename=filename,
            documents=pdf_docs,
            expected_collection=doc.vector_collection_id,
        )
        update_document_status(
            db=db,
            document_id=document_id,
            status="indexed",
            page_count=page_count,
        )
    except Exception as e:
        failure("index_failed", e, document_id)
        db.rollback()
        # A delete or reindex may have completed while the lock was released.
        db.query(Document).filter_by(id=document_id, user_id=user_id, status="processing").update(
            {"status": "failed", "page_count": page_count}
        )
        db.commit()
    finally:
        db.close()


def resume_indexing(cursor: int = 0, batch_size: int = 5) -> int:
    """Recover committed uploads whose in-process background task was lost."""
    cutoff = datetime.now(timezone.utc) - timedelta(minutes=5)
    with SessionLocal() as db:
        jobs = db.query(Document.id, Document.user_id, Document.filepath, Document.filename).filter(
            Document.status == "processing", Document.uploaded_at < cutoff,
            Document.user_id.isnot(None), Document.id > cursor,
        ).order_by(Document.id).limit(batch_size).all()
    for job in jobs:
        process_indexing_background(job.filepath, job.user_id, job.id, job.filename, recovery=True)
    return jobs[-1].id if len(jobs) == batch_size else 0


@router.get("", response_model=list[DocumentResponse])
@router.get("/", response_model=list[DocumentResponse])
def get_documents(
    search: str | None = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    docs = get_documents_by_user(db=db, user_id=current_user.id, search=search)
    return [DocumentResponse.model_validate(d) for d in docs]


@router.get("/stats", response_model=DocumentStats)
def get_stats(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    docs = get_documents_by_user(db=db, user_id=current_user.id)
    total_docs = len(docs)
    total_size = sum(d.file_size or 0 for d in docs)
    total_pages = sum(d.page_count or 0 for d in docs)
    indexed_count = sum(1 for d in docs if d.status == "indexed")

    return DocumentStats(
        total_documents=total_docs,
        total_file_size_bytes=total_size,
        total_pages=total_pages,
        indexed_count=indexed_count,
    )


@router.post("/upload", response_model=DocumentResponse)
@router.post("/upload/", response_model=DocumentResponse)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing upload filename.",
        )

    clean_filename = Path(file.filename).name
    if not clean_filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF files are supported.",
        )

    user_id = current_user.id
    user_upload_dir = Path(UPLOAD_DIR) / str(user_id)
    # Keep the display name in SQL. Long client filenames can exceed disk limits.
    file_path = user_upload_dir / f"{uuid4().hex}.pdf"
    file_size = 0
    created = False
    prepared = False
    try:
        user_upload_dir.mkdir(parents=True, exist_ok=True)
        with file_path.open("xb") as buffer:
            created = True
            while chunk := await file.read(CHUNK_READ_SIZE):
                file_size += len(chunk)
                if file_size > MAX_UPLOAD_SIZE_BYTES:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds maximum allowed size of {MAX_UPLOAD_SIZE_BYTES // (1024 * 1024)} MB.",
                    )
                buffer.write(chunk)
        if not file_size:
            raise HTTPException(400, "Uploaded file is empty (0 bytes).")

        collection_id = await run_in_threadpool(upload_collection_id)
        document = create_document(
            vector_collection_id=collection_id,
            db=db,
            filename=clean_filename,
            filepath=str(file_path),
            user_id=user_id,
            file_size=file_size,
            page_count=0,
            status="processing",
        )
        response = DocumentResponse.model_validate(document)
        prepared = True
    except HTTPException:
        raise
    except Exception as exc:
        db.rollback()
        failure("upload_failed", exc)
        raise HTTPException(503, "Document storage unavailable.") from exc
    finally:
        if created and not prepared:
            try:
                file_path.unlink(missing_ok=True)
            except OSError as exc:
                failure("upload_cleanup_failed", exc)

    # A lost commit acknowledgement can mean SQL already owns this file.
    # Never unlink after sending COMMIT without reconciling the database first.
    db.commit()
    background_tasks.add_task(
        process_indexing_background,
        file_path=str(file_path),
        user_id=user_id,
        document_id=response.id,
        filename=clean_filename,
    )

    return response


@router.post("/{document_id}/summary", response_model=DocumentSummaryResponse)
def generate_document_summary(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = get_document_by_id(db=db, document_id=document_id, user_id=current_user.id)
    if doc and doc.status == "deleting":
        raise HTTPException(409, "Deletion pending. Retry deletion.")
    if not doc or not os.path.exists(doc.filepath):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    try:
        sample_text, total_pages = extract_summary_sample(doc.filepath, max_pages=10, max_chars=7500)
    except Exception as e:
        failure("summary_read_failed", e, document_id)
        sample_text = ""
        total_pages = doc.page_count or 0

    if not sample_text:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Unable to extract readable text from this PDF document.",
        )

    prompt = f"""You are an expert document analyst AI. Generate a clear, accurate executive summary for the PDF document '{doc.filename}' ({total_pages} total pages), using the representative excerpts sampled across the beginning, middle, and end of the document.

Document Excerpts:
{sample_text}

Provide a structured, concise response using Markdown:
## 📌 Executive Summary
(2 clear, well-focused paragraphs summarizing the main subject, findings, and overall conclusions)

## 💡 Key Takeaways & Core Concepts
- Bullet point 1
- Bullet point 2
- Bullet point 3
- Bullet point 4
- Bullet point 5

## ❓ Suggested Questions to Ask
- Question 1
- Question 2
- Question 3
"""

    try:
        llm = ChatGroq(
            model=GROQ_MODEL,
            api_key=GROQ_API_KEY,
            temperature=0.3,
        )
        res = llm.invoke(prompt)
        summary_text = res.content
    except Exception as e:
        err_str = str(e)
        if "413" in err_str or "rate_limit_exceeded" in err_str or "TPM" in err_str:
            try:
                compact_prompt = prompt.replace(sample_text, sample_text[:3500])
                res = llm.invoke(compact_prompt)
                summary_text = res.content
            except Exception as retry_err:
                failure("summary_retry_failed", retry_err, document_id)
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail="Summary request exceeded API rate limits. Please try again in a moment.",
                )
        else:
            failure("summary_failed", e, document_id)
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to generate summary. Please try again later.",
            )

    return DocumentSummaryResponse(
        document_id=doc.id,
        filename=doc.filename,
        summary=summary_text,
    )


@router.delete("/{document_id}")
@router.delete("/{document_id}/")
def remove_document(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = get_document_by_id(db=db, document_id=document_id, user_id=current_user.id, lock=True)
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    # Commit intent before external side effects. A subsequent DELETE can resume
    # after interruption, including after the file has already been removed.
    if doc.status != "deleting":
        doc.status = "deleting"
        db.commit()
        doc = get_document_by_id(db, document_id, current_user.id, lock=True)
        if not doc:
            return {"message": "Document deleted successfully", "document_id": document_id}

    _finish_deletion(db, doc)
    return {"message": "Document deleted successfully", "document_id": document_id}


def _finish_deletion(db: Session, doc: Document):
    """Called only while holding the pending document row lock."""
    if not Path(doc.filepath).parent.is_dir():
        raise HTTPException(503, "Upload storage unavailable. Retry deletion.")
    if not doc.vector_collection_id:
        try:
            doc.vector_collection_id = legacy_collection_id(doc.id, doc.user_id, doc.filepath)
        except Exception as exc:
            raise HTTPException(503, "Cannot verify vector storage. Retry deletion.") from exc
        # Persist the identity before removing the only evidence in Chroma.
        document_id = doc.id
        db.commit()
        doc = db.query(Document).filter_by(id=document_id, status="deleting").with_for_update().first()
        if doc is None:
            return
    if not delete_document_vectors(doc.id, doc.vector_collection_id):
        raise HTTPException(503, "Vector cleanup failed. Retry deletion.")

    try:
        os.remove(doc.filepath)
    except FileNotFoundError:
        pass  # A previous attempt already removed the file.
    except OSError as exc:
        raise HTTPException(503, "File cleanup failed. Retry deletion.") from exc

    delete_document(db=db, document_id=doc.id, user_id=doc.user_id)


def retry_pending_deletions(after_id: int = 0, batch_size: int = 25) -> int:
    """Advance past failures so a broken file cannot starve later retries."""
    with SessionLocal() as db:
        ids = [row.id for row in db.query(Document.id).filter(
            Document.status == "deleting", Document.id > after_id
        ).order_by(Document.id).limit(batch_size)]

    for document_id in ids:
        try:
            with SessionLocal() as db:
                doc = db.query(Document).filter(
                    Document.id == document_id, Document.status == "deleting"
                ).with_for_update(skip_locked=True).first()
                if doc is not None:
                    _finish_deletion(db, doc)
        except Exception as exc:
            logging.getLogger(__name__).warning(
                "Deletion retry failed for document %s (%s)", document_id, type(exc).__name__
            )
    return ids[-1] if len(ids) == batch_size else 0


@router.post("/{document_id}/reindex", response_model=DocumentResponse)
@router.post("/{document_id}/reindex/", response_model=DocumentResponse)
def reindex_document(
    document_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    doc = get_document_by_id(db=db, document_id=document_id, user_id=current_user.id, lock=True)
    if doc and doc.status == "deleting":
        raise HTTPException(409, "Deletion pending. Retry deletion.")
    if not doc or not os.path.exists(doc.filepath):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document file not found",
        )

    try:
        pdf_docs = load_pdf(doc.filepath)
        store = create_vectorstore(
            file_path=doc.filepath,
            user_id=current_user.id,
            document_id=doc.id,
            filename=doc.filename,
            documents=pdf_docs,
            expected_collection=doc.vector_collection_id,
        )
        doc.vector_collection_id = str(store._collection.id)
        updated = update_document_status(
            db=db,
            document_id=doc.id,
            status="indexed",
            page_count=len(pdf_docs) if pdf_docs else doc.page_count,
        )
        return DocumentResponse.model_validate(updated)
    except Exception as e:
        failure("reindex_failed", e, document_id)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to re-index document. Verify the PDF contains extractable text.",
        )
