"""Keep SQLite conversation and message identifiers unique across deletions."""
from alembic import op
import sqlalchemy as sa

revision = "0011"
down_revision = "0010"


def upgrade():
    conn = op.get_bind()
    if conn.dialect.name != "sqlite":
        return

    def needs_upgrade(table):
        ddl = conn.scalar(sa.text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:name"),
                          {"name": table})
        return "AUTOINCREMENT" not in ddl.upper()

    def rebuild(table):
        with op.batch_alter_table(table, recreate="always",
                                  table_kwargs={"sqlite_autoincrement": True}):
            pass

    if needs_upgrade("conversations"):
        # Dropping the parent in batch mode can cascade into messages. Keep
        # foreign keys enabled and move the children aside for that operation.
        conn.exec_driver_sql("CREATE TEMP TABLE saved_messages_0011 AS SELECT * FROM messages")
        conn.exec_driver_sql("DELETE FROM messages")
        rebuild("conversations")
        conn.exec_driver_sql("INSERT INTO messages SELECT * FROM temp.saved_messages_0011")
        conn.exec_driver_sql("DROP TABLE temp.saved_messages_0011")
    if needs_upgrade("messages"):
        rebuild("messages")


def downgrade():
    raise RuntimeError("Restore a backup to preserve chat identities.")
