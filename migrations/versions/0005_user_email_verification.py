"""Add is_verified flag to users for email verification."""
from alembic import op
import sqlalchemy as sa

revision = "0005"
down_revision = "0004"


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "is_verified" not in {c["name"] for c in inspector.get_columns("users")}:
        op.add_column(
            "users",
            sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.false()),
        )


def downgrade():
    raise RuntimeError("Restore a backup to preserve user verification state.")
