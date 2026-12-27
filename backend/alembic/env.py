"""Alembic environment (Phase 03, ADR-0022).

Target metadata is SQLModel.metadata. The connection comes from the caller when
app/migrate.py runs Alembic at startup (config.attributes["connection"]);
otherwise from app.config, so the CLI uses the same DATABASE_URL as the app.
"""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine
from sqlmodel import SQLModel

from app import models  # noqa: F401  (registers every table on SQLModel.metadata)
from app.config import settings

config = context.config
target_metadata = SQLModel.metadata


def _run(connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


connection = config.attributes.get("connection")
if connection is not None:
    _run(connection)  # called from app/migrate.py: keep the app's logging setup
else:
    if config.config_file_name:
        fileConfig(config.config_file_name)
    if context.is_offline_mode():
        context.configure(url=settings.database_url, target_metadata=target_metadata,
                          literal_binds=True)  # fmt: skip
        with context.begin_transaction():
            context.run_migrations()
    else:
        engine = create_engine(settings.database_url)
        with engine.connect() as conn:
            _run(conn)
        engine.dispose()
