"""Remember the retrieval filter of the last successful turn."""
from alembic import op
import sqlalchemy as sa

revision = "0009"
down_revision = "0008"


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("conversations")}
    for name, kind in (("scope_document_id", sa.Integer()), ("scope_folder", sa.String(60))):
        if name not in existing:
            op.add_column("conversations", sa.Column(name, kind, nullable=True))


def downgrade():
    raise RuntimeError("Restore a backup to preserve conversation scope.")
