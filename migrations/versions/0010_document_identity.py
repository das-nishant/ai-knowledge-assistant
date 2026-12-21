"""Prevent SQLite from assigning a deleted document ID to a new upload."""
from alembic import op
import sqlalchemy as sa

revision = "0010"
down_revision = "0009"


def upgrade():
    conn = op.get_bind()
    if conn.dialect.name != "sqlite":
        return  # PostgreSQL already uses a sequence.
    ddl = conn.scalar(sa.text("SELECT sql FROM sqlite_master WHERE type='table' AND name='documents'"))
    if "AUTOINCREMENT" not in ddl.upper():
        with op.batch_alter_table("documents", recreate="always",
                                  table_kwargs={"sqlite_autoincrement": True}):
            pass

    # Deleted documents may still be selected by chats created before the upgrade.
    highest = conn.scalar(sa.text("SELECT max(scope_document_id) FROM conversations"))
    if highest:
        conn.execute(sa.text("""
            INSERT INTO sqlite_sequence(name, seq)
            SELECT 'documents', 0 WHERE NOT EXISTS
                (SELECT 1 FROM sqlite_sequence WHERE name='documents')
        """))
        conn.execute(sa.text("""
            UPDATE sqlite_sequence SET seq = max(seq, :highest) WHERE name='documents'
        """), {"highest": highest})


def downgrade():
    raise RuntimeError("Restore a backup to preserve document identities.")
