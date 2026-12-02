"""
Database session management.

Configures the SQLAlchemy engine and sessionmaker for PostgreSQL with
production-ready connection pooling and health-ping checks.
"""

from typing import Generator
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, Session
from app.core.config import settings

# Configure engine arguments based on dialect
engine_kwargs = {}
if settings.DATABASE_URL.startswith("sqlite"):
    engine_kwargs["connect_args"] = {"check_same_thread": False}
else:
    engine_kwargs["pool_pre_ping"] = True
    engine_kwargs["pool_size"] = settings.DB_POOL_SIZE
    engine_kwargs["max_overflow"] = settings.DB_MAX_OVERFLOW
    engine_kwargs["pool_timeout"] = settings.DB_POOL_TIMEOUT_SECONDS
    engine_kwargs["pool_recycle"] = settings.DB_POOL_RECYCLE_SECONDS

# Create SQLAlchemy engine (never echo raw SQL in production)
engine = create_engine(
    settings.DATABASE_URL,
    echo=bool(settings.DEBUG and not settings.is_production),
    **engine_kwargs,
)

# SessionLocal is a session factory
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """
    FastAPI dependency that generates a new database session per request.
    Ensures that the session is always closed when the request is finished.
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
