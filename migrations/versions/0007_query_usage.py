"""Preserve daily generation counts independently of conversation retention."""
from datetime import datetime, timezone
from alembic import op
import sqlalchemy as sa

revision = "0007"
down_revision = "0006"


def upgrade():
    conn = op.get_bind()
    columns = {c["name"] for c in sa.inspect(conn).get_columns("users")}
    if "query_day" not in columns:
        op.add_column("users", sa.Column("query_day", sa.Date()))
    if "query_count" not in columns:
        op.add_column("users", sa.Column("query_count", sa.Integer(), nullable=False, server_default="0"))

    midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    counts = conn.execute(sa.text("""
        SELECT c.user_id, COUNT(*) FROM conversations c
        JOIN messages m ON m.conversation_id = c.id
        WHERE m.role = 'user' AND m.created_at >= :start GROUP BY c.user_id
    """).bindparams(sa.bindparam("start", type_=sa.DateTime(timezone=True))), {"start": midnight})
    for user_id, count in counts:
        conn.execute(sa.text("""
            UPDATE users SET query_day = :day, query_count = :count
            WHERE id = :uid AND query_day IS NULL
        """).bindparams(sa.bindparam("day", type_=sa.Date())), {"uid": user_id, "day": midnight.date(), "count": count})


def downgrade():
    raise RuntimeError("Restore a backup to retain daily generation counts.")
