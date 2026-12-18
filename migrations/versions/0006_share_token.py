"""Add optional share_token column to conversations for read-only public links."""
from alembic import op
import sqlalchemy as sa

revision = "0006"
down_revision = "0005"


def upgrade():
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    cols = {c["name"] for c in inspector.get_columns("conversations")}
    if "share_token" not in cols:
        op.add_column("conversations", sa.Column("share_token", sa.String(), nullable=True))
    indexes = {idx["name"] for idx in inspector.get_indexes("conversations")}
    if "ix_conversations_share_token" not in indexes:
        op.create_index("ix_conversations_share_token", "conversations", ["share_token"], unique=True)


def downgrade():
    raise RuntimeError("Restore a backup to preserve shared conversation links.")
