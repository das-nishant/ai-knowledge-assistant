"""Vector store utilities for the RAG pipeline."""
import os
from functools import partial
from pathlib import Path
from uuid import uuid4
from langchain_chroma import Chroma

from app.core.events import failure
from app.core.config import CHROMA_PERSIST_DIR
from app.rag.loader import load_document
from app.rag.splitter import split_documents
from app.rag.embeddings import get_embedding_model


def upload_collection_id() -> str:
    """Bind before queuing indexing so even a failed upload can be cleaned up."""
    return str(Chroma(persist_directory=CHROMA_PERSIST_DIR)._collection.id)


def get_vectorstore():
    embeddings = get_embedding_model()
    return Chroma(
        persist_directory=CHROMA_PERSIST_DIR,
        embedding_function=embeddings,
    )


def create_vectorstore(*args, **kwargs):
    """Convenience entry point for callers without a SQL publication step."""
    return prepare_index(*args, **kwargs)()


def prepare_index(
    file_path: str,
    user_id: int | None = None,
    document_id: int | None = None,
    filename: str | None = None,
    documents: list | None = None,
    expected_collection: str | None = None,
    index_key: str | None = None,
    retire_after_commit: list[str] | None = None,
):
    clean_filename = filename or os.path.basename(file_path)

    # Use pre-loaded documents if provided, otherwise load from disk
    if documents is None:
        documents = load_document(file_path)

    if not documents:
        raise ValueError(f"No readable pages found in '{clean_filename}'.")

    # Filter pages that contain actual text before splitting
    non_empty_docs = [doc for doc in documents if doc.page_content and doc.page_content.strip()]
    if not non_empty_docs:
        raise ValueError(f"No extractable text found in '{clean_filename}'.")

    chunks = split_documents(non_empty_docs)
    if not chunks:
        raise ValueError(f"Failed to produce text chunks for '{clean_filename}'.")

    # Enrich metadata and prepend page headers for page-specific embeddings
    for chunk in chunks:
        chunk.metadata["filename"] = clean_filename
        if user_id is not None:
            chunk.metadata["user_id"] = int(user_id)
        if document_id is not None:
            chunk.metadata["document_id"] = int(document_id)

        if index_key:
            chunk.metadata["index_key"] = index_key

        page_num = 1
        if "page" in chunk.metadata:
            try:
                raw_page = int(chunk.metadata["page"])
                # pypdf metadata['page'] is 0-indexed. Convert to 1-indexed pages.
                page_num = raw_page + 1
                chunk.metadata["page"] = page_num
            except (ValueError, TypeError):
                chunk.metadata["page"] = 1

        # Prepend explicit page header so dense embeddings match queries like 'page 5'
        header = f"Page {page_num} of {clean_filename}: "
        if not chunk.page_content.startswith("Page "):
            chunk.page_content = header + chunk.page_content

    vectorstore = get_vectorstore()
    if expected_collection and str(vectorstore._collection.id) != expected_collection:
        raise RuntimeError("Unexpected vector collection")
    texts = [chunk.page_content for chunk in chunks]
    vectors = vectorstore.embeddings.embed_documents(texts)
    return partial(_write_index, vectorstore, document_id, texts, vectors,
                   [chunk.metadata for chunk in chunks], retire_after_commit)


def _write_index(vectorstore, document_id, texts, vectors, metadata, retire_after_commit):
    # Keep the previous index until every replacement chunk has been written.
    old_ids = []
    if document_id is not None:
        old_ids = vectorstore.get(where={"document_id": int(document_id)}, include=[])["ids"]
    new_ids = [str(uuid4()) for _ in texts]
    try:
        vectorstore._collection.upsert(
            documents=texts, embeddings=vectors, metadatas=metadata, ids=new_ids,
        )
        if retire_after_commit is not None:
            retire_after_commit.extend(old_ids)
        elif old_ids:
            vectorstore.delete(ids=old_ids)
    except Exception:
        vectorstore.delete(ids=new_ids)
        raise

    return vectorstore


def _existing_collection():
    # Opening a missing mount with the normal constructor creates an empty store.
    if not (Path(CHROMA_PERSIST_DIR) / "chroma.sqlite3").is_file():
        raise RuntimeError("Vector storage unavailable")
    return Chroma(
        persist_directory=CHROMA_PERSIST_DIR, create_collection_if_not_exists=False
    )._collection


def remove_retired_vectors(document_id, user_id, collection_id, active_key, ids):
    """Check the exact pre-publication IDs without loading an embedding model."""
    collection = _existing_collection()
    if not active_key or str(collection.id) != collection_id:
        raise RuntimeError("Cannot verify index identity")
    for start in range(0, len(ids), 500):
        batch = ids[start:start + 500]
        rows = collection.get(ids=batch, include=["metadatas"])
        if not rows["ids"]:
            continue  # Already removed in an earlier attempt.
        if any(not m or m.get("document_id") != document_id
               or m.get("user_id") != user_id or m.get("index_key") == active_key
               for m in rows["metadatas"]):
            raise RuntimeError("Cannot verify retired vectors")
        collection.delete(ids=rows["ids"])
        if collection.get(ids=batch, include=[])["ids"]:
            raise RuntimeError("Incomplete vector deletion")


def collection_available(expected_id: str) -> bool:
    """An unattended retry must never initialize a replacement store."""
    try:
        return str(_existing_collection().id) == expected_id
    except Exception as exc:
        failure("index_storage_unavailable", exc)
        return False


def legacy_collection_id(document_id: int, user_id: int, filepath: str) -> str:
    """Require evidence of ownership before binding a pre-migration document."""
    collection = _existing_collection()
    rows = collection.get(where={"document_id": document_id}, include=["metadatas"])
    metadata = rows["metadatas"]
    if not metadata or not all(
        m and m.get("user_id") == user_id and m.get("source") == filepath for m in metadata
    ):
        raise RuntimeError("Cannot verify original vector collection")
    return str(collection.id)


def delete_document_vectors(document_id: int, expected_collection: str) -> bool:
    try:
        collection = _existing_collection()
        if str(collection.id) != expected_collection:
            return False
        where = {"document_id": int(document_id)}
        collection.delete(where=where)
        return not collection.get(where=where, limit=1, include=[])["ids"]
    except Exception as e:
        failure("vector_delete_failed", e, document_id)
        return False
