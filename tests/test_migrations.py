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
