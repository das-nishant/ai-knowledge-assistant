"""Track ownership and renewal of background indexing jobs."""
from alembic import op
import sqlalchemy as sa

revision = "0012"
down_revision = "0011"


def upgrade():
    existing = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("documents")}
    for column in (sa.Column("index_owner", sa.String(32)),
                   sa.Column("index_heartbeat", sa.DateTime(timezone=True))):
        if column.name not in existing:
            op.add_column("documents", column)


def downgrade():
    raise RuntimeError("Stop workers and restore a pre-upgrade backup.")
