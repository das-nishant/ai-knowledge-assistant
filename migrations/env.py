from alembic import context
from sqlalchemy import text

import app.models  # register all tables
from app.core.database import Base, engine


def run(connection):
    context.configure(connection=connection, target_metadata=Base.metadata,
                      render_as_batch=connection.dialect.name == "sqlite")
    with context.begin_transaction():
        if connection.dialect.name == "postgresql":
            # Serialize simultaneous deployment workers before checking the version.
            connection.execute(text("SELECT pg_advisory_xact_lock(174638217)"))
        context.run_migrations()


if context.is_offline_mode():
    raise RuntimeError("Legacy schema detection requires an online connection.")

connection = context.config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    with engine.begin() as connection:
        run(connection)
