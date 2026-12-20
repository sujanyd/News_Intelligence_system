"""
Pytest configuration and shared fixtures.

Provides isolated database session fixtures, an in-memory Qdrant fixture,
the standard `client` fixture (compatible with legacy endpoint tests), and
`strict_client` (zero auth overrides, enforcing full RBAC and security controls).
"""

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from app.main import app
from app.models import Base
from app.models.user import User, UserRole, AccountStatus
from app.db.session import get_db
from app.api.deps import require_admin_for_ops, require_user_for_ops
from app.core.rate_limit import rate_limiter
from app.services.vector_db import (
    VectorDatabaseService,
    set_vector_db_service,
)

# Use an in-memory SQLite database for fast, isolated, and self-contained tests
TEST_DB_URL = "sqlite:///:memory:"


@pytest.fixture(autouse=True)
def reset_rate_limiter_fixture():
    """Keep sliding-window rate limits isolated across test functions."""
    rate_limiter.reset()
    yield
    rate_limiter.reset()


@pytest.fixture(autouse=True)
def in_memory_vector_db():
    """
    Ensures every test runs against a clean, isolated in-memory Qdrant instance.
    Prevents tests from attempting network calls to a remote Qdrant server.
    """
    mem_client = QdrantClient(":memory:")
    test_vdb = VectorDatabaseService(client=mem_client)
    set_vector_db_service(test_vdb)
    yield test_vdb
    set_vector_db_service(None)


@pytest.fixture(scope="session")
def test_engine():
    """
    Creates the database engine and tables for the test session.
    Enables SQLite foreign key enforcement.
    """
    engine = create_engine(
        TEST_DB_URL,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    Base.metadata.create_all(bind=engine)
    yield engine
    Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def db_session(test_engine):
    """
    Yields an isolated database session per test function.
    Rolls back any changes made during the test.
    """
    connection = test_engine.connect()
    transaction = connection.begin()
    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=connection)
    session = session_factory()

    yield session

    session.close()
    if transaction.is_active:
        transaction.rollback()
    connection.close()


@pytest.fixture(scope="function")
def client(db_session):
    """
    FastAPI test client with the database dependency overridden
    to use the isolated test session.
    Overrides `require_admin_for_ops` ONLY so pre-auth legacy source/ingestion
    regression tests continue running without altering their assertions;
    `/api/v1/admin/*` and `/api/v1/workspace/*` remain strictly enforced.
    """
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    def _legacy_ops_admin():
        return User(
            id=0,
            email="legacy-test-ops@parallax.local",
            password_hash="not-used",
            display_name="Legacy Test Ops",
            role=UserRole.ADMIN,
            account_status=AccountStatus.ACTIVE,
        )

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[require_admin_for_ops] = _legacy_ops_admin
    app.dependency_overrides[require_user_for_ops] = _legacy_ops_admin
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def strict_client(db_session):
    """
    Strict FastAPI test client with ZERO authentication or RBAC overrides.
    Used for verifying production authorization, RBAC, MFA, Google OAuth, and SSRF controls.
    """
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
