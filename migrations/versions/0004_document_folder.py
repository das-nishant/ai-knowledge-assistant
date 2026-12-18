"""Add optional folder column to documents for grouping and scoped chat."""
from alembic import op
import sqlalchemy as sa

revision = "0004"
down_revision = "0003"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "folder" not in {c["name"] for c in inspector.get_columns("documents")}:
        op.add_column("documents", sa.Column("folder", sa.String(), nullable=True))


def downgrade():
    raise RuntimeError("Restore a backup to preserve document folder assignments.")
