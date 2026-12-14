"""Bridge databases created by either migration history."""
from alembic import op
import sqlalchemy as sa

revision = "0003"
down_revision = "0002"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    for table, column in [
        ("users", sa.Column("session_version", sa.Integer, nullable=False, server_default="0")),
        ("documents", sa.Column("vector_collection_id", sa.String)),
        ("documents", sa.Column("index_key", sa.String)),
    ]:
        if column.name not in {c["name"] for c in inspector.get_columns(table)}:
            op.add_column(table, column)


def downgrade():
    raise RuntimeError("Restore a backup to preserve collection and session data.")
