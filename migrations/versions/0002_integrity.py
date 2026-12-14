"""Validate existing records, enforce ownership and index common queries."""
from alembic import op
import sqlalchemy as sa

revision = "0002"
down_revision = "0001"

REQUIRED = {
    "documents": ["user_id"],
    "conversations": ["user_id"],
    "messages": ["conversation_id", "role", "content"],
}
INDEXES = {
    "ix_documents_user_uploaded": ("documents", ["user_id", "uploaded_at", "id"]),
    "ix_documents_user_status": ("documents", ["user_id", "status"]),
    "ix_conversations_user_updated": ("conversations", ["user_id", "updated_at", "id"]),
    "ix_messages_conversation_created": ("messages", ["conversation_id", "created_at", "id"]),
}


def set_nullable(nullable):
    for table, names in REQUIRED.items():
        with op.batch_alter_table(table) as batch:
            for name in names:
                batch.alter_column(name, nullable=nullable)


def upgrade():
    connection = op.get_bind()
    for table, names in REQUIRED.items():
        for name in names:
            if connection.scalar(sa.text(f"SELECT 1 FROM {table} WHERE {name} IS NULL LIMIT 1")):
                raise RuntimeError(f"Repair NULL values in {table}.{name} before upgrading")
    set_nullable(False)
    inspector = sa.inspect(connection)
    for name, (table, columns) in INDEXES.items():
        existing = {idx["name"]: idx for idx in inspector.get_indexes(table)}
        if name not in existing:
            op.create_index(name, table, columns)
        elif existing[name]["column_names"] != columns or existing[name]["unique"]:
            raise RuntimeError(f"Existing index {name} has an incompatible definition")


def downgrade():
    for name, (table, _) in INDEXES.items():
        op.drop_index(name, table_name=table)
    set_nullable(True)
