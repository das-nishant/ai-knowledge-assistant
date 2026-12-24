"""Persist outstanding vector deletions with the replacement index."""
from alembic import op
import sqlalchemy as sa

revision = "0013"
down_revision = "0012"


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("documents")
    if not any(c["name"] == "retired_vector_ids" for c in columns):
        op.add_column("documents", sa.Column("retired_vector_ids", sa.JSON(), nullable=True))


def downgrade():
    raise RuntimeError("Drain pending vector cleanup and restore a pre-upgrade backup.")
