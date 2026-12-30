"""Run separately from the SQLite suite against an ephemeral PostgreSQL database."""
import os
from datetime import datetime, timedelta, timezone
import secrets
import unittest
from unittest.mock import patch
from tempfile import TemporaryDirectory
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.schema import CreateSchema, DropSchema


class PostgresSmoke(unittest.TestCase):
    def test_startup_and_authenticated_request(self):
        schema = "smoke_" + uuid4().hex
        admin = create_engine(os.environ["DATABASE_URL"])
        self.assertEqual(admin.dialect.name, "postgresql")
        with admin.begin() as connection:
            connection.execute(CreateSchema(schema))
        try:
            os.environ["PGOPTIONS"] = f"-c search_path={schema}"
            os.environ["SECRET_KEY"] = secrets.token_hex(32)
            from app.main import app
            with TestClient(app) as client:
                self.assertEqual(client.get("/health").json()["database"], "connected")
                registration = client.post("/auth/register", json={
                    "name": "Smoke Test", "email": "test@example.com",
                    "password": secrets.token_hex(16),
                })
                self.assertEqual(registration.status_code, 200)
                token = registration.json()["access_token"]
                profile = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
                self.assertEqual(profile.json()["email"], "test@example.com")

            # Use independent connections after stopping the periodic worker.
            from concurrent.futures import ThreadPoolExecutor
            from fastapi import HTTPException
            from app.core.database import SessionLocal
            from app.services import usage_service
            from app.services import auth_limits
            from starlette.requests import Request

            def reserve_login(index):
                request = Request({"type": "http", "client": (f"192.0.2.{index}", 5000)})
                with SessionLocal() as db:
                    try:
                        auth_limits.enforce(db, request, "login", "reader@example.org")
                        return 200
                    except HTTPException as exc:
                        return exc.status_code

            with patch.dict(auth_limits.LIMITS, login=(10, 2)), ThreadPoolExecutor(6) as workers:
                self.assertEqual(sorted(workers.map(reserve_login, range(6))), [200, 200] + [429] * 4)

            def attempt(_):
                with SessionLocal() as db:
                    try:
                        usage_service.reserve_generation(db, profile.json()["id"])
                        return 200
                    except HTTPException as exc:
                        return exc.status_code

            with patch.object(usage_service, "USER_DAILY_QUERY_LIMIT", 1), ThreadPoolExecutor(2) as pool:
                self.assertEqual(sorted(pool.map(attempt, range(2))), [200, 429])

            from app.api import document
            from app.models.document import Document
            with TemporaryDirectory() as folder, patch.object(
                document, "delete_document_vectors", return_value=True
            ) as delete, document.SessionLocal() as owner:
                path = Path(folder) / "pending.pdf"
                path.touch()
                owner.add(Document(filename=path.name, filepath=str(path),
                                   user_id=profile.json()["id"], status="deleting", vector_collection_id="test"))
                owner.commit()
                owner.query(Document).with_for_update().one()
                document.retry_pending_deletions()
                delete.assert_not_called()
                self.assertTrue(path.exists())
                owner.rollback()
                document.retry_pending_deletions()
                delete.assert_called_once()
                self.assertFalse(path.exists())

                path.touch()
                owner.add(Document(filename=path.name, filepath=str(path),
                    user_id=profile.json()["id"], status="processing", vector_collection_id="test",
                    uploaded_at=datetime.now(timezone.utc) - timedelta(hours=1)))
                owner.commit()
                owner.query(Document).with_for_update().one()
                with patch.object(document, "collection_available", return_value=True), \
                     patch.object(document, "load_pdf", return_value=[1]), \
                     patch.object(document, "prepare_index") as index:
                    document.resume_indexing()
                    index.assert_not_called()
                    owner.rollback()

                    def prepare(**kwargs):
                        # A separate connection must be able to edit the row
                        # during embedding preparation, without waiting.
                        with SessionLocal.begin() as other:
                            row = other.query(Document).with_for_update(nowait=True).one()
                            row.folder = "Moved"
                        with SessionLocal() as contender:
                            self.assertIsNone(document.index_jobs.claim(
                                contender, kwargs["document_id"], kwargs["user_id"], str(path)
                            ))
                        return lambda: None

                    index.side_effect = prepare
                    document.resume_indexing()
                    index.assert_called_once()
                    self.assertEqual(owner.query(Document).one().status, "indexed")
                    self.assertEqual(owner.query(Document).one().folder, "Moved")
            from concurrent.futures import ThreadPoolExecutor
            from fastapi import HTTPException
            from app.services import usage_service as limits
            uid = profile.json()["id"]

            def upload(index):
                with document.SessionLocal() as db:
                    try:
                        document._lock_upload_capacity(db, uid, 1)
                        db.add(Document(user_id=uid, filename=str(index), filepath=str(index), file_size=1))
                        db.commit()
                        return 200
                    except HTTPException as exc:
                        return exc.status_code

            # One indexed document remains and there is only one slot left.
            with patch.object(limits, "USER_DOCUMENT_LIMIT", 2), ThreadPoolExecutor(2) as workers:
                self.assertEqual(sorted(workers.map(upload, range(2))), [200, 403])
        finally:
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
            admin.dispose()
