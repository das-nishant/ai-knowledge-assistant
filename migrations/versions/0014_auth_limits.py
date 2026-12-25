"""Shared authentication throttling counters."""
from alembic import op
import sqlalchemy as sa

revision = "0014"
down_revision = "0013"


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("auth_limits"):
        op.create_table(
            "auth_limits",
            sa.Column("bucket", sa.String(64), primary_key=True),
            sa.Column("attempts", sa.Integer, nullable=False),
            sa.Column("expires", sa.BigInteger, nullable=False),
        )
        op.create_index("ix_auth_limits_expires", "auth_limits", ["expires"])


def downgrade():
    op.drop_table("auth_limits")
