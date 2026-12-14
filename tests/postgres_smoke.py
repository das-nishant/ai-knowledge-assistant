"""Run separately from the SQLite suite against an ephemeral PostgreSQL database."""
import os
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
            from app.api import document
            from app.models.document import Document
            with TemporaryDirectory() as folder, patch.object(
                document, "delete_document_vectors", return_value=True
            ) as delete, document.SessionLocal() as owner:
                path = Path(folder) / "pending.pdf"
                path.touch()
                owner.add(Document(filename=path.name, filepath=str(path),
                                   status="deleting", vector_collection_id="test"))
                owner.commit()
                owner.query(Document).with_for_update().one()
                document.retry_pending_deletions()
                delete.assert_not_called()
                self.assertTrue(path.exists())
                owner.rollback()
                document.retry_pending_deletions()
                delete.assert_called_once()
                self.assertFalse(path.exists())
        finally:
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
            admin.dispose()
