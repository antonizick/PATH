"""Database engine + session management.

Synchronous SQLModel engine. Phase 0 favours reliability and simplicity over
async throughput (a single local user); streaming LLM calls use their own httpx
client and do not hold a DB session open.
"""

from collections.abc import Iterator

from sqlmodel import Session, create_engine

from .config import settings

engine = create_engine(
    settings.database_url,
    echo=False,
    pool_pre_ping=True,  # survive Postgres container restarts
)


def init_db() -> str:
    """Bring the schema to the Alembic head (create, adopt or upgrade; app/migrate.py)."""
    from .migrate import migrate

    return migrate(engine)


def get_session() -> Iterator[Session]:
    """FastAPI dependency yielding a transactional session."""
    with Session(engine) as session:
        yield session
