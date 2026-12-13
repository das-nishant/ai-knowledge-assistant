"""Run separately from the SQLite suite against an ephemeral PostgreSQL database."""
import os
import secrets
import unittest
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
        finally:
            with admin.begin() as connection:
                connection.execute(DropSchema(schema, cascade=True))
            admin.dispose()
