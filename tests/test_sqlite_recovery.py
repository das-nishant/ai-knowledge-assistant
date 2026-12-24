from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

import test_api as fixtures
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api import document
from app.models.document import Document
from app.models.user import User


class SQLiteRestartTests(unittest.TestCase):
    def test_startup_recovers_expired_job_and_respects_current_heartbeat(self):
        main = fixtures.main_app
        with TemporaryDirectory() as folder:
            path = Path(folder) / "notes.txt"
            path.write_text("example")
            url = f"sqlite:///{folder}/restart.db"
            original = create_engine(url)
            try:
                fixtures.Base.metadata.create_all(original)
                now = datetime.now(timezone.utc)
                old = now - timedelta(hours=1)
                with sessionmaker(original).begin() as db:
                    db.add(User(id=1, name="Test", email="test@example.com", hashed_password="unused"))
                    for i, heartbeat in [(1, old), (2, now)]:
                        db.add(Document(id=i, user_id=1, filename=path.name, filepath=str(path),
                                        uploaded_at=old, status="processing", index_owner=str(i),
                                        index_heartbeat=heartbeat, vector_collection_id="original"))
            finally:
                original.dispose()

            restarted = create_engine(url)
            sessions = sessionmaker(restarted)
            scanned = Event()

            def scan(cursor):
                result = document.resume_indexing(cursor)
                scanned.set()
                return result

            try:
                with patch.object(main, "engine", restarted), patch.object(main, "resume_indexing", scan), \
                     patch.object(document, "SessionLocal", sessions), \
                     patch.object(document, "collection_available", return_value=True), \
                     patch.object(document, "prepare_index") as prepare, TestClient(main.app):
                    self.assertTrue(scanned.wait(10))
                    prepare.assert_called_once()
                    self.assertEqual(prepare.call_args.kwargs["document_id"], 1)
                    with sessions() as db:
                        self.assertEqual(db.get(Document, 1).status, "indexed")
                        self.assertEqual(db.get(Document, 2).status, "processing")
                        self.assertEqual(db.get(Document, 2).index_owner, "2")
            finally:
                restarted.dispose()
