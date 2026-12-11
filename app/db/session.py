"""Database engine and session management."""

from typing import Generator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.logging import get_logger
from app.db.base import Base

logger = get_logger(__name__)

_settings = get_settings()

engine = create_engine(
    _settings.sqlalchemy_database_uri,
    pool_size=_settings.db_pool_size,
    max_overflow=_settings.db_max_overflow,
    pool_pre_ping=True,
    echo=_settings.db_echo,
)

SessionLocal = sessionmaker(
    autocommit=False,
    autoflush=False,
    bind=engine,
)


def init_db() -> None:
    """Explicit helper for creating tables in isolated local/test contexts.

    Production and standard development schemas are managed via Alembic migrations.
    """
    # Import models so metadata is registered before create_all
    from app.db import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    logger.info("Database schema initialized.")


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a SQLAlchemy session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
