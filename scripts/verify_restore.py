"""Offline consistency check for an isolated restore. See docs/recovery.md."""
from pathlib import Path
import sqlite3
from contextlib import closing


def verify(rows, vector_dir):
    metadata = (Path(vector_dir) / "chroma.sqlite3").resolve()
    with closing(sqlite3.connect(metadata.as_uri() + "?mode=ro", uri=True)) as db:
        collection = db.execute("SELECT id FROM collections WHERE name = ?", ("langchain",)).fetchone()
    if not collection:
        raise RuntimeError("Default Chroma collection missing")
    checked = 0
    for row in rows:
        file = Path(row.filepath)
        if row.vector_collection_id != collection[0] or not file.is_file() or file.stat().st_size != row.file_size:
            raise RuntimeError(f"Check file and collection for document {row.id}")
        checked += 1
    return checked


if __name__ == "__main__":
    from sqlalchemy import select
    from app.core.config import CHROMA_PERSIST_DIR
    from app.core.database import SessionLocal
    from app.models.document import Document

    with SessionLocal() as session:
        rows = session.scalars(select(Document).where(Document.status == "indexed").execution_options(yield_per=100))
        print("Indexed files checked", verify(rows, CHROMA_PERSIST_DIR))
