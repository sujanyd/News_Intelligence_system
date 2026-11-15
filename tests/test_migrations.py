"""
Migration regression test (PostgreSQL only).

Runs `alembic upgrade head` on a brand-new, empty PostgreSQL database and checks
that every table is created and the head revision is recorded.

Regression: the revision id "0002_remaining_tables_and_constraints" (37 characters)
did not fit Alembic's default VARCHAR(32) version column, so the migration failed
on a fresh PostgreSQL database (SQLite does not check the length).

Skips when DATABASE_URL is not a reachable PostgreSQL server.
"""

import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.models import Base

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def test_alembic_upgrade_head_on_empty_postgresql_database(monkeypatch):
    if not settings.DATABASE_URL.startswith("postgresql"):
        pytest.skip("Configured DATABASE_URL is not PostgreSQL.")

    server_url = make_url(settings.DATABASE_URL)
    admin_engine = create_engine(
        server_url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )
    try:
        with admin_engine.connect():
            pass
    except OperationalError as err:
        pytest.skip(f"PostgreSQL server not reachable: {err}")

    # A throwaway database, so the real one is never touched
    temp_name = f"migration_test_{uuid.uuid4().hex[:8]}"
    with admin_engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{temp_name}"'))

    temp_url = server_url.set(database=temp_name).render_as_string(hide_password=False)
    try:
        # alembic/env.py reads the URL from the settings
        monkeypatch.setattr(settings, "DATABASE_URL", temp_url)
        alembic_cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
        command.upgrade(alembic_cfg, "head")

        head = ScriptDirectory.from_config(alembic_cfg).get_current_head()
        temp_engine = create_engine(temp_url)
        try:
            with temp_engine.connect() as conn:
                version = conn.execute(text("SELECT version_num FROM alembic_version")).scalar()
            tables = set(inspect(temp_engine).get_table_names())
        finally:
            temp_engine.dispose()

        assert version == head
        # Every table the models define exists after the migrations
        assert set(Base.metadata.tables) <= tables
    finally:
        with admin_engine.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{temp_name}" WITH (FORCE)'))
        admin_engine.dispose()
