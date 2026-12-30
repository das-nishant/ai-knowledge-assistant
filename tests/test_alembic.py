import test_api  # Configure isolated test settings.
import unittest

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.migrations import upgrade_database


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        self.addCleanup(self.engine.dispose)
        with self.engine.begin() as connection:
            config = Config("alembic.ini")
            config.attributes["connection"] = connection
            command.upgrade(config, "0001")
            connection.execute(text("INSERT INTO users(name,email,hashed_password) VALUES ('A','a@example.com','dummy')"))
            connection.execute(text("INSERT INTO conversations(user_id,title) VALUES (1,'Title')"))
            connection.execute(text("INSERT INTO messages(conversation_id,role,content) VALUES (1,'user','hello')"))
            connection.execute(text("INSERT INTO documents(user_id,filename,filepath) VALUES (1,'a.pdf','path')"))
            # Simulate the pre-Alembic installation.
            connection.execute(text("ALTER TABLE documents DROP COLUMN index_key"))
            connection.execute(text("DELETE FROM alembic_version"))

    def test_existing_records_survive_repeat_upgrade(self):
        upgrade_database(self.engine)
        upgrade_database(self.engine)
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT content FROM messages")), "hello")
            self.assertEqual(connection.scalar(text("SELECT filename FROM documents")), "a.pdf")
            columns = {c["name"]: c for c in inspect(connection).get_columns("documents")}
            self.assertIn("index_key", columns)
            self.assertIn("index_owner", columns)
            self.assertIn("index_heartbeat", columns)
            self.assertIsNone(connection.scalar(text("SELECT retired_vector_ids FROM documents")))
            self.assertTrue(inspect(connection).has_table("auth_limits"))
            self.assertFalse(columns["user_id"]["nullable"])
            self.assertIn("ix_documents_user_status", {i["name"] for i in inspect(connection).get_indexes("documents")})

    def test_missing_owner_requires_explicit_repair(self):
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE documents SET user_id=NULL"))
        with self.assertRaisesRegex(RuntimeError, "documents.user_id"):
            upgrade_database(self.engine)
        with self.engine.connect() as connection:
            self.assertEqual(connection.scalar(text("SELECT filename FROM documents")), "a.pdf")
