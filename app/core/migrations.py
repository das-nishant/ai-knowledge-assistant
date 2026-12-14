"""Transactional forward migrations. Run with python -m app.core.migrations."""
from alembic import command
from alembic.config import Config
from pathlib import Path
from sqlalchemy import inspect, text

from app.core.database import Base, engine
import app.models  # Register all tables before bootstrapping a new database.


def baseline(conn):
    Base.metadata.create_all(bind=conn)
    if conn.dialect.name == "sqlite":
        if "session_version" not in {c["name"] for c in inspect(conn).get_columns("users")}:
            conn.execute(text("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0"))
        if "vector_collection_id" not in {c["name"] for c in inspect(conn).get_columns("documents")}:
            conn.execute(text("ALTER TABLE documents ADD COLUMN vector_collection_id VARCHAR"))
    if conn.dialect.name == "postgresql":
        conn.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS session_version INTEGER NOT NULL DEFAULT 0"))
        conn.execute(text("ALTER TABLE documents ADD COLUMN IF NOT EXISTS vector_collection_id VARCHAR"))
        conn.execute(text('ALTER TABLE documents ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;'))
        conn.execute(text('ALTER TABLE documents ADD COLUMN IF NOT EXISTS file_size INTEGER DEFAULT 0;'))
        conn.execute(text('ALTER TABLE documents ADD COLUMN IF NOT EXISTS page_count INTEGER DEFAULT 0;'))
        conn.execute(text('ALTER TABLE documents ADD COLUMN IF NOT EXISTS status VARCHAR DEFAULT \'indexed\';'))
        conn.execute(text('ALTER TABLE conversations ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE CASCADE;'))
        conn.execute(text('ALTER TABLE conversations ADD COLUMN IF NOT EXISTS updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW();'))
        conn.execute(text('ALTER TABLE messages ADD COLUMN IF NOT EXISTS sources JSON;'))

# Append only. Keep upgrades compatible with databases created from current models.
REVISIONS = (baseline,)


def migrate(target):
    with target.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(736229421)"))
        elif conn.dialect.name == "sqlite":
            # Explicit transaction includes DDL in sqlite3 legacy transaction mode.
            if not conn.connection.driver_connection.in_transaction:
                conn.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            raise RuntimeError("Schema migrations require SQLite or PostgreSQL")

        conn.execute(text("CREATE TABLE IF NOT EXISTS assistant_migrations (revision INTEGER PRIMARY KEY)"))
        applied = list(conn.scalars(text("SELECT revision FROM assistant_migrations ORDER BY revision")))
        if len(applied) > len(REVISIONS) or applied != list(range(1, len(applied) + 1)):
            raise RuntimeError("Unsupported schema revision history")
        for index in range(len(applied), len(REVISIONS)):
            REVISIONS[index](conn)
            conn.execute(text("INSERT INTO assistant_migrations (revision) VALUES (:revision)"),
                         {"revision": index + 1})

        # Adopt legacy databases and run Alembic under the same lock and transaction.
        config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
        config.attributes["connection"] = conn
        command.upgrade(config, "head")


upgrade_database = migrate


if __name__ == "__main__":
    migrate(engine)
