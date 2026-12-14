"""Create missing tables and adopt existing installations without dropping data."""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None


def timestamp(name):
    return sa.Column(name, sa.DateTime(timezone=True), server_default=sa.func.now())


def owner():
    return sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id", ondelete="CASCADE"))


def upgrade():
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())

    def create(name, *columns):
        if name in tables:
            return
        op.create_table(name, sa.Column("id", sa.Integer, primary_key=True), *columns)
        op.create_index(f"ix_{name}_id", name, ["id"])

    create("users", sa.Column("name", sa.String, nullable=False),
           sa.Column("email", sa.String, nullable=False),
           sa.Column("hashed_password", sa.String, nullable=False), timestamp("created_at"))
    if "users" not in tables:
        op.create_index("ix_users_email", "users", ["email"], unique=True)
    create("conversations", owner(), sa.Column("title", sa.String),
           timestamp("created_at"), timestamp("updated_at"))
    create("documents", owner(), sa.Column("filename", sa.String, nullable=False),
           sa.Column("filepath", sa.String, nullable=False), sa.Column("file_size", sa.Integer),
           sa.Column("page_count", sa.Integer), sa.Column("status", sa.String),
           sa.Column("index_key", sa.String), timestamp("uploaded_at"))
    create("messages", sa.Column("conversation_id", sa.Integer,
           sa.ForeignKey("conversations.id", ondelete="CASCADE")),
           sa.Column("role", sa.String), sa.Column("content", sa.Text),
           sa.Column("sources", sa.JSON), timestamp("created_at"))

    # Cover the columns added by the previous startup schema sync.
    additions = {
        "documents": [owner(), sa.Column("file_size", sa.Integer, server_default="0"),
                      sa.Column("page_count", sa.Integer, server_default="0"),
                      sa.Column("status", sa.String, server_default="indexed"),
                      sa.Column("index_key", sa.String)],
        "conversations": [owner(), timestamp("updated_at")],
        "messages": [sa.Column("sources", sa.JSON)],
    }
    for table, columns in additions.items():
        if table not in tables:
            continue
        existing = {c["name"] for c in inspector.get_columns(table)}
        with op.batch_alter_table(table, naming_convention={
            "fk": "fk_%(table_name)s_%(column_0_name)s"
        }) as batch:
            for column in columns:
                if column.name not in existing:
                    batch.add_column(column)


def downgrade():
    raise RuntimeError("The baseline may contain pre-existing data. Restore a backup instead.")
