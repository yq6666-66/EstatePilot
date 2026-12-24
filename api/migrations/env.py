"""Same migration route for CLI use and API startup."""

from alembic import context

from app.db import create_db_engine, guard_database, settings
from app.models import Base


def run(connection):
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    cfg = settings()
    engine = create_db_engine(cfg)
    with engine.begin() as conn:
        guard_database(conn, cfg)
        run(conn)
