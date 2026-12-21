"""Store only the public fields of an explicitly shared conversation."""
from alembic import op
import sqlalchemy as sa

revision = "0008"
down_revision = "0007"


def upgrade():
    columns = sa.inspect(op.get_bind()).get_columns("conversations")
    if "share_snapshot" not in {column["name"] for column in columns}:
        op.add_column("conversations", sa.Column("share_snapshot", sa.JSON(), nullable=True))


def downgrade():
    raise RuntimeError("Restore a backup to preserve conversation snapshots.")
