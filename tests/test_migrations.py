from unittest import TestCase
from unittest.mock import patch

from sqlalchemy import create_engine, inspect, text

import test_api  # Configure isolated application settings.
from app.core import migrations


class MigrationTests(TestCase):
    def test_upgrade_and_rollback(self):
        engine = create_engine("sqlite://")
        with engine.begin() as conn:
            conn.exec_driver_sql("CREATE TABLE users (id INTEGER PRIMARY KEY)")
            conn.exec_driver_sql("INSERT INTO users VALUES (1)")
        migrations.migrate(engine)
        migrations.migrate(engine)

        def broken(conn):
            conn.exec_driver_sql("CREATE TABLE partial (id INTEGER)")
            raise RuntimeError("interrupted")

        with patch.object(migrations, "REVISIONS", (migrations.baseline, broken)):
            with self.assertRaisesRegex(RuntimeError, "interrupted"):
                migrations.migrate(engine)
        self.assertFalse(inspect(engine).has_table("partial"))
        with engine.begin() as conn:
            self.assertEqual(conn.scalar(text("SELECT session_version FROM users")), 0)
            self.assertEqual(list(conn.scalars(text("SELECT revision FROM assistant_migrations"))), [1])
            conn.exec_driver_sql("INSERT INTO assistant_migrations VALUES (3)")
        with self.assertRaisesRegex(RuntimeError, "Unsupported"):
            migrations.migrate(engine)

    def test_document_identity_survives_deletion_and_upgrade(self):
        engine = create_engine("sqlite://")
        with engine.begin() as conn:
            config = migrations.Config("alembic.ini")
            config.attributes["connection"] = conn
            migrations.command.upgrade(config, "0009")
            conn.exec_driver_sql("INSERT INTO users (id, name, email, hashed_password) VALUES (1,'a','a','x')")
            conn.exec_driver_sql("INSERT INTO conversations (user_id, scope_document_id) VALUES (1,9)")
            insert = "INSERT INTO documents (user_id, filename, filepath) VALUES (1,'a.pdf','a.pdf')"
            original = conn.exec_driver_sql(insert).lastrowid
            migrations.command.upgrade(config, "head")
            self.assertEqual(conn.exec_driver_sql("SELECT id FROM documents").scalar(), original)
            self.assertIn("ix_documents_user_status", {i["name"] for i in inspect(conn).get_indexes("documents")})
            next_id = conn.exec_driver_sql(insert).lastrowid
            self.assertGreater(next_id, 9)
            conn.exec_driver_sql("DELETE FROM documents")
            self.assertGreater(conn.exec_driver_sql(insert).lastrowid, next_id)

    def test_chat_ids_and_history_survive_sqlite_upgrade(self):
        engine = create_engine("sqlite://")
        with engine.begin() as conn:
            config = migrations.Config("alembic.ini")
            config.attributes["connection"] = conn
            migrations.command.upgrade(config, "0010")
        with engine.begin() as conn:
            config.attributes["connection"] = conn
            sql = conn.exec_driver_sql
            sql("PRAGMA foreign_keys=ON")
            self.assertEqual(sql("PRAGMA foreign_keys").scalar(), 1)
            sql("INSERT INTO users (id, name, email, hashed_password) VALUES (1,'a','a','x')")
            sql("INSERT INTO conversations (id,user_id,share_token) VALUES (5,1,'saved')")
            sql("INSERT INTO messages (id,conversation_id,role,content) VALUES (7,5,'user','hello')")
            migrations.command.upgrade(config, "head")
            self.assertEqual(sql("SELECT share_token FROM conversations WHERE id=5").scalar(), "saved")
            self.assertEqual(sql("SELECT content FROM messages WHERE id=7 AND conversation_id=5").scalar(), "hello")
            sql("DELETE FROM conversations")
            self.assertEqual(sql("SELECT count(*) FROM messages").scalar(), 0)
            cid = sql("INSERT INTO conversations (user_id) VALUES (1)").lastrowid
            mid = sql("INSERT INTO messages (conversation_id, role, content) VALUES (?, 'user','new')", (cid,)).lastrowid
            self.assertGreater(cid, 5)
            self.assertGreater(mid, 7)
            self.assertEqual(sql("PRAGMA foreign_key_check").all(), [])
