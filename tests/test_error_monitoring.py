"""
Comprehensive Backend Tests for Centralized Error Monitoring.

Covers all 15 verification areas:
1. Exception capture & safe public error responses
2. Source location extraction (file, function, line number)
3. Request ID correlation & ContextVar propagation
4. SHA-256 error grouping & fingerprinting
5. Concurrent occurrence counting (multi-threaded SQLite & PostgreSQL)
6. Automated recurrence detection / reopening
7. Admin + MFA authorization & audit logging
8. Centralized secret redaction
9. Frontend telemetry abuse prevention (16 KB cap, rate limit, XSS, extra="forbid")
10. Database outage fallback, bounded queue overflow & recursion guard
11. Retention & cleanup (dry-run and destructive mode)
12. Critical alert deduplication & cooldown
13. Sanitized JSON & Markdown diagnostic exports
14. Alembic migration 0006 upgrade / downgrade round-trip
15. Non-intrusive service integration hooks
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import logging
import os
from pathlib import Path
import time
import uuid

from alembic import command
from alembic.config import Config
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.rate_limit import rate_limiter
from app.core.redaction import redact_secrets, redact_value, sanitize_untrusted_text
from app.core.security import create_access_token, generate_totp_code, hash_password
from app.core.tracing import (
    StructuredJSONFormatter,
    ensure_request_id,
    get_request_id,
    sanitize_request_id,
    trace_context,
)
from app.models import Base
from app.models.admin import AdminAuditLog
from app.models.error_monitoring import ErrorIssue, ErrorOccurrence, ErrorStatusHistory
from app.models.user import AccountStatus, User, UserRole, UserSession
from app.services.error_monitoring import (
    ErrorAlertManager,
    ErrorEventPayload,
    ErrorMonitoringPipeline,
    _capture_guard,
    build_event_from_exception,
    capture_exception,
    capture_service_errors,
    cleanup_old_error_records,
    compute_error_fingerprint,
    error_alert_manager,
    extract_source_location,
    record_error_sync,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _create_user_and_token(
    db_session,
    *,
    email: str,
    role: UserRole = UserRole.USER,
    mfa_enabled: bool = False,
    session_mfa_verified: bool = False,
    token_mfa_verified: bool = False,
):
    user = User(
        email=email,
        password_hash=hash_password("StrongPass!1234"),
        display_name=email.split("@")[0],
        role=role,
        account_status=AccountStatus.ACTIVE,
        mfa_enabled=mfa_enabled,
        mfa_secret="JBSWY3DPEHPK3PXP" if mfa_enabled else None,
        email_verified_at=datetime.now(timezone.utc),
    )
    db_session.add(user)
    db_session.flush()

    sess = UserSession(
        user_id=user.id,
        refresh_token_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        expires_at=datetime.now(timezone.utc) + timedelta(days=7),
        mfa_verified=session_mfa_verified,
    )
    db_session.add(sess)
    db_session.commit()

    token = create_access_token(
        subject=user.id,
        role=role.value,
        extra_claims={"sid": sess.id, "mfa_verified": token_mfa_verified},
    )
    return user, token


def _pg_url_if_available() -> str | None:
    """Return a local PostgreSQL URL if reachable, else None."""
    candidates = [
        os.environ.get("TEST_POSTGRES_URL"),
        os.environ.get("DATABASE_URL"),
        settings.DATABASE_URL,
        "postgresql://postgres:postgres@localhost:5433/news_bias_db",
        "postgresql://postgres:postgres@localhost:5432/news_bias_db",
    ]
    for url in candidates:
        if not url or not url.startswith("postgresql"):
            continue
        try:
            eng = create_engine(url, connect_args={"connect_timeout": 2})
            with eng.connect() as conn:
                conn.execute(text("SELECT 1"))
            eng.dispose()
            return url
        except Exception:
            continue
    return None


# ---------------------------------------------------------------------------
# 1 & 2. Exception Capture & Source Location Extraction
# ---------------------------------------------------------------------------


def _deep_helper_that_fails():
    raise RuntimeError("Synthetic failure on article_id=42 with token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcdefghijk")


def test_source_location_extraction_and_redaction():
    try:
        _deep_helper_that_fails()
    except RuntimeError as exc:
        src_file, func_name, line_no, stack = extract_source_location(exc)
        assert src_file is not None and src_file.endswith("test_error_monitoring.py")
        assert func_name == "_deep_helper_that_fails"
        assert isinstance(line_no, int) and line_no > 0
        assert stack is not None
        assert "[REDACTED_JWT]" in stack
        assert "eyJhbGciOiJIUzI1NiJ9" not in stack


def test_unhandled_exception_handler_returns_safe_response_and_captures(monkeypatch):
    from app.main import create_application

    captured = []

    def fake_capture(exc, **kwargs):
        captured.append((type(exc).__name__, kwargs))
        return {"fingerprint": "abc", "queued": True}

    monkeypatch.setattr("app.main.capture_exception", fake_capture)
    monkeypatch.setattr("app.services.error_monitoring.capture_exception", fake_capture)
    test_app = create_application()

    @test_app.get("/_test_boom")
    def _boom():
        raise ValueError("Internal secret password=MySuperSecret123")

    @test_app.get("/_test_db_boom")
    def _db_boom():
        raise OperationalError("SELECT 1", {}, Exception("db down"))

    with TestClient(test_app, raise_server_exceptions=False) as tc:
        r1 = tc.get("/_test_boom", headers={"X-Request-ID": "req-corr-001"})
        assert r1.status_code == 500
        assert r1.headers.get("X-Request-ID") == "req-corr-001"
        body1 = r1.json()
        assert body1["detail"] == "An internal server error occurred."
        assert body1["request_id"] == "req-corr-001"
        assert "MySuperSecret123" not in r1.text

        r2 = tc.get("/_test_db_boom", headers={"X-Request-ID": "req-db-002"})
        assert r2.status_code == 500
        assert r2.json()["request_id"] == "req-db-002"

    assert len(captured) == 2
    assert captured[0][0] == "ValueError"
    assert captured[0][1]["service"] == "api"
    assert captured[0][1]["request_id"] == "req-corr-001"
    assert captured[1][0] == "OperationalError"
    assert captured[1][1]["service"] == "database"
    assert captured[1][1]["request_id"] == "req-db-002"


# ---------------------------------------------------------------------------
# 3. Request Correlation & Structured JSON Logging
# ---------------------------------------------------------------------------


def test_request_id_sanitization_and_context_propagation(strict_client):
    assert sanitize_request_id("valid_req-123.abc") == "valid_req-123.abc"
    assert sanitize_request_id("<script>alert(1)</script>") is None
    assert sanitize_request_id("a" * 65) is None
    assert sanitize_request_id("bad\r\nHeader: injected") is None

    # Valid header echoed
    r_ok = strict_client.get("/health", headers={"X-Request-ID": "trace-abc-999"})
    assert r_ok.status_code == 200
    assert r_ok.headers["X-Request-ID"] == "trace-abc-999"

    # Malicious header replaced with fresh UUID4
    r_bad = strict_client.get("/health", headers={"X-Request-ID": "<img src=x onerror=alert(1)>"})
    assert r_bad.status_code == 200
    assert r_bad.headers["X-Request-ID"] != "<img src=x onerror=alert(1)>"
    assert sanitize_request_id(r_bad.headers["X-Request-ID"]) == r_bad.headers["X-Request-ID"]

    # ContextVar propagation + structured JSON log redaction
    with trace_context(request_id="bg-job-42", service="scheduler") as rid:
        assert rid == "bg-job-42"
        assert get_request_id() == "bg-job-42"
        formatter = StructuredJSONFormatter()
        rec = logging.LogRecord(
            name="parallax.test",
            level=logging.ERROR,
            pathname="app/services/scheduler.py",
            lineno=123,
            msg="DB failed postgresql://admin:SuperSecretPass@db.internal:5432/prod",
            args=(),
            exc_info=None,
        )
        formatted = json.loads(formatter.format(rec))
        assert formatted["request_id"] == "bg-job-42"
        assert formatted["service"] == "scheduler"
        assert "SuperSecretPass" not in formatted["message"]
        assert "postgresql://admin:[REDACTED]@db.internal:5432/prod" in formatted["message"]

    assert get_request_id() is None


# ---------------------------------------------------------------------------
# 4. Error Grouping & SHA-256 Fingerprinting
# ---------------------------------------------------------------------------


def test_fingerprint_groups_volatile_messages_and_separates_distinct_errors(db_session):
    fp1 = compute_error_fingerprint(
        service="rss_ingestion",
        exception_type="TimeoutError",
        source_file="app/services/rss_ingestion.py",
        function_name="fetch_and_parse_feed",
        message="Timeout on article 1042 at 2026-12-23T01:02:03Z for 192.168.1.5 id 550e8400-e29b-41d4-a716-446655440000",
    )
    fp2 = compute_error_fingerprint(
        service="rss_ingestion",
        exception_type="TimeoutError",
        source_file="app/services/rss_ingestion.py",
        function_name="fetch_and_parse_feed",
        message="Timeout on article 9999 at 2026-12-24T11:22:33Z for 10.0.0.8 id 123e4567-e89b-12d3-a456-426614174000",
    )
    fp3 = compute_error_fingerprint(
        service="qdrant",
        exception_type="TimeoutError",
        source_file="app/services/vector_db.py",
        function_name="search_similar",
        message="Timeout on article 1042",
    )
    assert len(fp1) == 64
    assert fp1 == fp2
    assert fp1 != fp3

    ev1 = ErrorEventPayload(
        service="rss_ingestion",
        severity="error",
        exception_type="TimeoutError",
        source_file="app/services/rss_ingestion.py",
        function_name="fetch_and_parse_feed",
        line_number=455,
        message="Timeout on article 1042",
        request_id="req-1",
    )
    ev2 = ErrorEventPayload(
        service="rss_ingestion",
        severity="critical",
        exception_type="TimeoutError",
        source_file="app/services/rss_ingestion.py",
        function_name="fetch_and_parse_feed",
        line_number=455,
        message="Timeout on article 2048",
        request_id="req-2",
    )
    r1 = record_error_sync(ev1, db=db_session)
    r2 = record_error_sync(ev2, db=db_session)
    assert r1["issue_id"] == r2["issue_id"]
    assert r2["occurrence_count"] == 2

    issue = db_session.execute(select(ErrorIssue).where(ErrorIssue.id == r1["issue_id"])).scalar_one()
    assert issue.occurrence_count == 2
    assert issue.severity == "critical"  # Escalated from error -> critical
    assert issue.last_request_id == "req-2"


# ---------------------------------------------------------------------------
# 5. Concurrent Occurrence Counting (SQLite & Live PostgreSQL)
# ---------------------------------------------------------------------------


def test_concurrent_occurrence_counting_sqlite(tmp_path):
    db_file = tmp_path / "concurrent_errors.db"
    engine = create_engine(
        f"sqlite:///{db_file}",
        connect_args={"check_same_thread": False, "timeout": 30},
    )
    Base.metadata.create_all(bind=engine)
    factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)

    alerts = ErrorAlertManager(cooldown_seconds=300)

    def _worker(i: int):
        ev = ErrorEventPayload(
            service="embeddings",
            severity="error",
            exception_type="RuntimeError",
            source_file="app/services/embedding.py",
            function_name="generate_article_embedding",
            line_number=595,
            message=f"Embedding batch failed for article {i}",
            request_id=f"conc-req-{i}",
        )
        return record_error_sync(ev, session_factory=factory, alert_manager=alerts)

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(_worker, range(20)))

    assert all(r is not None for r in results)
    issue_ids = {r["issue_id"] for r in results}
    assert len(issue_ids) == 1

    with factory() as s:
        issue = s.execute(select(ErrorIssue)).scalar_one()
        occ_count = s.execute(select(ErrorOccurrence)).scalars().all()
        assert issue.occurrence_count == 20
        assert len(occ_count) == 20

    engine.dispose()


def test_concurrent_occurrence_counting_and_reopen_postgres():
    pg_url = _pg_url_if_available()
    if not pg_url:
        pytest.skip("Live PostgreSQL not reachable in this environment")

    schema_name = f"err_mon_test_{uuid.uuid4().hex[:10]}"
    engine = create_engine(pg_url, pool_size=15, max_overflow=10)

    with engine.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))

    schema_engine = create_engine(
        pg_url,
        pool_size=15,
        max_overflow=10,
        connect_args={"options": f"-csearch_path={schema_name}"},
    )
    try:
        # Create users + error monitoring tables inside isolated temporary schema
        tables = [
            Base.metadata.tables["users"],
            Base.metadata.tables["error_issues"],
            Base.metadata.tables["error_occurrences"],
            Base.metadata.tables["error_status_history"],
        ]
        Base.metadata.create_all(bind=schema_engine, tables=tables)
        factory = sessionmaker(autocommit=False, autoflush=False, bind=schema_engine)
        alerts = ErrorAlertManager(cooldown_seconds=300)

        def _worker(i: int):
            ev = ErrorEventPayload(
                service="database",
                severity="error",
                exception_type="OperationalError",
                source_file="app/db/session.py",
                function_name="get_db",
                line_number=40,
                message=f"PG pool timeout on query {i}",
                request_id=f"pg-req-{i}",
            )
            return record_error_sync(ev, session_factory=factory, alert_manager=alerts)

        with ThreadPoolExecutor(max_workers=10) as pool:
            results = list(pool.map(_worker, range(20)))

        assert all(r is not None for r in results)
        assert len({r["issue_id"] for r in results}) == 1

        # Mark resolved, then fire 10 concurrent recurrences: must produce EXACTLY 1 automated reopen!
        with factory() as s:
            issue = s.execute(select(ErrorIssue)).scalar_one()
            assert issue.occurrence_count == 20
            issue.status = "resolved"
            issue.resolved_at = datetime.now(timezone.utc)
            s.commit()

        with ThreadPoolExecutor(max_workers=10) as pool:
            reopen_results = list(pool.map(_worker, range(20, 30)))

        assert sum(1 for r in reopen_results if r["reopened"]) == 1

        with factory() as s:
            issue = s.execute(select(ErrorIssue)).scalar_one()
            assert issue.occurrence_count == 30
            assert issue.status == "reopened"
            assert issue.reopened_count == 1
            assert issue.resolved_at is None
            history = s.execute(select(ErrorStatusHistory)).scalars().all()
            assert len(history) == 1
            assert history[0].from_status == "resolved"
            assert history[0].to_status == "reopened"
            assert history[0].is_automated is True
    finally:
        schema_engine.dispose()
        with engine.begin() as conn:
            conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        engine.dispose()


# ---------------------------------------------------------------------------
# 6 & 7. Recurrence Detection, Admin + MFA Authorization, Audit Logs & All Endpoints
# ---------------------------------------------------------------------------


def test_admin_endpoints_rbac_mfa_workflow_and_reopen(strict_client, db_session):
    _, user_token = _create_user_and_token(db_session, email="normal@parallax.test", role=UserRole.USER)
    _, unverified_admin_token = _create_user_and_token(
        db_session,
        email="admin_nomfa@parallax.test",
        role=UserRole.ADMIN,
        mfa_enabled=True,
        session_mfa_verified=False,
        token_mfa_verified=False,
    )
    admin_user, verified_admin_token = _create_user_and_token(
        db_session,
        email="admin_ok@parallax.test",
        role=UserRole.ADMIN,
        mfa_enabled=True,
        session_mfa_verified=True,
        token_mfa_verified=True,
    )

    admin_paths = [
        ("GET", "/api/v1/admin/errors/summary"),
        ("GET", "/api/v1/admin/errors/trends"),
        ("GET", "/api/v1/admin/errors/services"),
        ("GET", "/api/v1/admin/errors/issues"),
        ("GET", "/api/v1/admin/errors/export"),
        ("GET", "/api/v1/admin/errors/health"),
    ]
    for method, path in admin_paths:
        # Guest -> 401
        r_guest = strict_client.request(method, path)
        assert r_guest.status_code == 401, f"{path} allowed guest"
        # Normal USER -> 403
        r_user = strict_client.request(method, path, headers={"Authorization": f"Bearer {user_token}"})
        assert r_user.status_code == 403, f"{path} allowed normal user"
        # Unverified MFA admin -> 403
        r_nomfa = strict_client.request(
            method, path, headers={"Authorization": f"Bearer {unverified_admin_token}"}
        )
        assert r_nomfa.status_code == 403, f"{path} allowed unverified MFA admin"

    # Seed an issue via telemetry endpoint
    tel_resp = strict_client.post(
        "/api/v1/telemetry/frontend-errors",
        json={
            "message": "TypeError: Cannot read properties of undefined (reading 'title')",
            "exception_type": "TypeError",
            "error_code": "REACT_RENDER_ERROR",
            "severity": "error",
            "source_file": "src/pages/Articles.jsx",
            "function_name": "ArticleRow",
            "line_number": 142,
            "route": "/#/articles",
            "request_id": "fe-corr-123",
        },
    )
    assert tel_resp.status_code == 202
    tel_data = tel_resp.json()
    assert tel_data["accepted"] is True
    issue_id = tel_data["issue_id"]
    assert issue_id is not None

    auth_hdr = {"Authorization": f"Bearer {verified_admin_token}"}

    # Summary / Trends / Services / Issues / Detail / Occurrences / Health
    summary = strict_client.get("/api/v1/admin/errors/summary?hours=24", headers=auth_hdr)
    assert summary.status_code == 200
    assert summary.json()["total_issues"] >= 1
    assert summary.json()["open_issues"] >= 1

    trends = strict_client.get("/api/v1/admin/errors/trends?hours=24&bucket=hour", headers=auth_hdr)
    assert trends.status_code == 200
    assert len(trends.json()["points"]) >= 1

    services = strict_client.get("/api/v1/admin/errors/services?hours=24", headers=auth_hdr)
    assert services.status_code == 200
    assert any(s["service"] == "frontend" for s in services.json()["services"])

    issues_list = strict_client.get(
        "/api/v1/admin/errors/issues?service=frontend&search=ArticleRow&sort_by=occurrence_count",
        headers=auth_hdr,
    )
    assert issues_list.status_code == 200
    assert issues_list.json()["total"] == 1
    assert issues_list.json()["items"][0]["id"] == issue_id

    detail = strict_client.get(f"/api/v1/admin/errors/issues/{issue_id}", headers=auth_hdr)
    assert detail.status_code == 200
    assert detail.json()["latest_occurrence"]["request_id"] == "fe-corr-123"

    occs = strict_client.get(
        f"/api/v1/admin/errors/issues/{issue_id}/occurrences?request_id=fe-corr-123",
        headers=auth_hdr,
    )
    assert occs.status_code == 200
    assert occs.json()["total"] == 1

    health = strict_client.get("/api/v1/admin/errors/health", headers=auth_hdr)
    assert health.status_code == 200
    assert health.json()["components"]["database"]["healthy"] is True
    assert "error_pipeline" in health.json()["components"]

    # Add investigation note
    note_resp = strict_client.post(
        f"/api/v1/admin/errors/issues/{issue_id}/notes",
        headers=auth_hdr,
        json={"note": "Checked stack trace; missing null guard in ArticleRow."},
    )
    assert note_resp.status_code == 201
    assert note_resp.json()["changed_by_user_id"] == admin_user.id

    # Mark resolved -> sets resolved_at & records AdminAuditLog
    resolve_resp = strict_client.patch(
        f"/api/v1/admin/errors/issues/{issue_id}/status",
        headers=auth_hdr,
        json={"status": "resolved", "note": "Fixed in commit abc123"},
    )
    assert resolve_resp.status_code == 200
    assert resolve_resp.json()["status"] == "resolved"
    assert resolve_resp.json()["resolved_at"] is not None

    audit_entries = db_session.execute(
        select(AdminAuditLog).where(AdminAuditLog.resource_type == "error_issue")
    ).scalars().all()
    assert len(audit_entries) == 2

    # Recurrence arrives -> MUST automatically reopen!
    tel_again = strict_client.post(
        "/api/v1/telemetry/frontend-errors",
        json={
            "message": "TypeError: Cannot read properties of undefined (reading 'title')",
            "exception_type": "TypeError",
            "error_code": "REACT_RENDER_ERROR",
            "severity": "error",
            "source_file": "src/pages/Articles.jsx",
            "function_name": "ArticleRow",
            "line_number": 142,
            "request_id": "fe-corr-reopen-456",
        },
    )
    assert tel_again.status_code == 202
    assert tel_again.json()["status"] == "reopened"

    reopened_detail = strict_client.get(f"/api/v1/admin/errors/issues/{issue_id}", headers=auth_hdr).json()
    assert reopened_detail["status"] == "reopened"
    assert reopened_detail["reopened_count"] == 1
    assert reopened_detail["resolved_at"] is None
    assert reopened_detail["occurrence_count"] == 2
    assert any(
        h["is_automated"] and h["from_status"] == "resolved" and h["to_status"] == "reopened"
        for h in reopened_detail["status_history"]
    )


# ---------------------------------------------------------------------------
# 8. Secret Redaction
# ---------------------------------------------------------------------------


def test_centralized_secret_redaction():
    raw = (
        "Authorization: Bearer super_secret_bearer_token_99999 "
        "jwt=eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiI0MiJ9.signature123456 "
        "openai=sk-proj-1234567890abcdef1234567890 "
        "google=AIzaSyD-1234567890abcdefghijklmno "
        "db=postgresql://postgres:TopSecretDBPass@10.0.0.5:5432/parallax "
        "enc=enc:v1:abcDEF123456== "
        "url=https://api.example.com/cb?api_key=my_secret_key_77&ok=1"
    )
    cleaned = redact_secrets(raw)
    for forbidden in (
        "super_secret_bearer_token_99999",
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "sk-proj-1234567890abcdef1234567890",
        "AIzaSyD-1234567890abcdefghijklmno",
        "TopSecretDBPass",
        "enc:v1:abcDEF123456==",
        "my_secret_key_77",
    ):
        assert forbidden not in cleaned

    nested = redact_value(
        {
            "authorization": "Bearer secret123",
            "smtp_password": "mail-password-999",
            "safe_field": "<b>hello</b> <script>alert(1)</script> javascript:evil()",
        }
    )
    assert nested["authorization"] == "[REDACTED]"
    assert nested["smtp_password"] == "[REDACTED]"
    assert "<script>" not in nested["safe_field"]
    assert "javascript:" not in nested["safe_field"]


# ---------------------------------------------------------------------------
# 9. Frontend Telemetry Abuse Prevention
# ---------------------------------------------------------------------------


def test_telemetry_abuse_prevention(strict_client, db_session, monkeypatch):
    # 1. Oversized payload (> 16 KB) -> 413
    oversized = {"message": "A" * 20000}
    r_big = strict_client.post("/api/v1/telemetry/frontend-errors", json=oversized)
    assert r_big.status_code == 413

    # 2. Unknown fields (extra="forbid") -> 422
    r_extra = strict_client.post(
        "/api/v1/telemetry/frontend-errors",
        json={"message": "Valid error", "is_admin": True},
    )
    assert r_extra.status_code == 422

    # 3. XSS & secrets stripped before storage
    r_xss = strict_client.post(
        "/api/v1/telemetry/frontend-errors",
        json={
            "message": "<script>alert('xss')</script>Failed with Bearer mysecretjwtvalue12345",
            "route": "javascript:alert(1)",
            "metadata": {"cookie": "parallax_refresh_token=abc", "note": "<img src=x onerror=alert(1)>ok"},
        },
    )
    assert r_xss.status_code == 202
    issue_id = r_xss.json()["issue_id"]
    issue = db_session.execute(select(ErrorIssue).where(ErrorIssue.id == issue_id)).scalar_one()
    assert "<script>" not in issue.sanitized_message
    assert "mysecretjwtvalue12345" not in issue.sanitized_message

    occ = db_session.execute(
        select(ErrorOccurrence).where(ErrorOccurrence.issue_id == issue_id)
    ).scalar_one()
    ctx = json.loads(occ.context_json)
    assert "javascript:" not in ctx["route"]
    assert ctx["metadata"]["cookie"] == "[REDACTED]"
    assert "<img" not in ctx["metadata"]["note"]

    # 4. Rate limiting -> 429 with Retry-After
    monkeypatch.setattr(settings, "TELEMETRY_RATE_LIMIT_PER_MINUTE", 3)
    rate_limiter.reset()
    for _ in range(3):
        res = strict_client.post("/api/v1/telemetry/frontend-errors", json={"message": "Rate limit check"})
        assert res.status_code == 202
    res_429 = strict_client.post("/api/v1/telemetry/frontend-errors", json={"message": "Rate limit check"})
    assert res_429.status_code == 429
    assert "Retry-After" in res_429.headers


# ---------------------------------------------------------------------------
# 10. Database Failure Fallback, Queue Bounds & Recursion Guard
# ---------------------------------------------------------------------------


def test_db_failure_fallback_queue_overflow_and_recursion_guard(caplog):
    def broken_session_factory():
        raise OperationalError("SELECT 1", {}, Exception("postgres unavailable"))

    ev = ErrorEventPayload(
        service="api",
        severity="critical",
        exception_type="RuntimeError",
        message="Failed while DB down password=DontLeakMe99",
        request_id="fallback-req-1",
    )

    with caplog.at_level(logging.ERROR, logger="parallax.error_fallback"):
        res = record_error_sync(ev, session_factory=broken_session_factory, max_retries=1)

    assert res is None
    assert any("error_monitoring_fallback" in rec.message for rec in caplog.records)
    assert all("DontLeakMe99" not in rec.message for rec in caplog.records)

    # Bounded queue overflow drops safely & emits fallback
    small_pipe = ErrorMonitoringPipeline(maxsize=10, session_factory=broken_session_factory)
    # Do not start worker so queue fills deterministically; simulate full queue
    for _ in range(10):
        small_pipe._queue.put_nowait(ev)
    # Mark thread as alive stub so enqueue doesn't spin a real thread during this test
    class _AliveStub:
        def is_alive(self):
            return True

    small_pipe._thread = _AliveStub()
    accepted = small_pipe.enqueue(ev)
    assert accepted is False
    assert small_pipe.dropped_events == 1

    # Recursion guard prevents infinite re-entry
    _capture_guard.active = True
    try:
        assert record_error_sync(ev, session_factory=broken_session_factory) is None
        assert capture_exception(RuntimeError("recursive")) is None
    finally:
        _capture_guard.active = False


# ---------------------------------------------------------------------------
# 11. Retention & Cleanup (Dry-Run vs Execute)
# ---------------------------------------------------------------------------


def test_retention_cleanup_dry_run_and_execute(db_session):
    old_ts = datetime.now(timezone.utc) - timedelta(days=45)
    recent_ts = datetime.now(timezone.utc) - timedelta(days=2)

    # 1. Old resolved issue + old occurrence -> eligible for deletion
    ev_old = ErrorEventPayload(
        service="rss_ingestion",
        severity="error",
        exception_type="OldResolvedErr",
        message="Ancient resolved bug",
        occurred_at=old_ts,
    )
    r_old = record_error_sync(ev_old, db=db_session)
    old_issue = db_session.execute(select(ErrorIssue).where(ErrorIssue.id == r_old["issue_id"])).scalar_one()
    old_issue.status = "resolved"
    old_issue.last_seen_at = old_ts
    old_issue.first_seen_at = old_ts

    # 2. Old OPEN issue -> MUST be preserved!
    ev_open = ErrorEventPayload(
        service="api",
        severity="critical",
        exception_type="OldOpenErr",
        message="Long standing open bug",
        occurred_at=old_ts,
    )
    r_open = record_error_sync(ev_open, db=db_session)

    # 3. Recent resolved issue -> MUST be preserved!
    ev_recent = ErrorEventPayload(
        service="nlp",
        severity="warning",
        exception_type="RecentErr",
        message="Recent resolved bug",
        occurred_at=recent_ts,
    )
    r_recent = record_error_sync(ev_recent, db=db_session)
    recent_issue = db_session.execute(
        select(ErrorIssue).where(ErrorIssue.id == r_recent["issue_id"])
    ).scalar_one()
    recent_issue.status = "resolved"
    db_session.commit()

    dry = cleanup_old_error_records(db_session, retention_days=30, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["issues_eligible"] == 1
    assert dry["occurrences_eligible"] == 2
    assert dry["issues_deleted"] == 0
    assert dry["occurrences_deleted"] == 0

    executed = cleanup_old_error_records(db_session, retention_days=30, dry_run=False)
    assert executed["dry_run"] is False
    assert executed["issues_deleted"] == 1
    assert executed["occurrences_deleted"] == 2

    remaining_ids = {row.id for row in db_session.execute(select(ErrorIssue)).scalars().all()}
    assert r_old["issue_id"] not in remaining_ids
    assert r_open["issue_id"] in remaining_ids
    assert r_recent["issue_id"] in remaining_ids


# ---------------------------------------------------------------------------
# 12. Alert Deduplication & Cooldown
# ---------------------------------------------------------------------------


def test_alert_deduplication_and_cooldown():
    mgr = ErrorAlertManager(cooldown_seconds=60)
    crit_ev = ErrorEventPayload(
        service="database",
        severity="critical",
        exception_type="OperationalError",
        message="PostgreSQL primary unavailable",
    )
    warn_ev = ErrorEventPayload(
        service="rss_ingestion",
        severity="warning",
        exception_type="TimeoutError",
        message="Single feed slow",
    )

    # Warnings do not alert
    assert mgr.evaluate_and_dispatch(event=warn_ev, issue_id=1, now_monotonic=100.0) is False

    # First critical dispatches
    assert mgr.evaluate_and_dispatch(event=crit_ev, issue_id=2, now_monotonic=100.0) is True
    # Within cooldown -> deduplicated
    assert mgr.evaluate_and_dispatch(event=crit_ev, issue_id=2, now_monotonic=120.0) is False
    assert mgr.evaluate_and_dispatch(event=crit_ev, issue_id=2, now_monotonic=159.0) is False
    # After cooldown -> dispatches again
    assert mgr.evaluate_and_dispatch(event=crit_ev, issue_id=2, now_monotonic=161.0) is True

    snap = mgr.snapshot(now_monotonic=165.0)
    assert snap["total_alerts_dispatched"] == 2
    assert snap["total_alerts_deduplicated"] == 2
    assert snap["active_cooldown_fingerprints"] == 1


# ---------------------------------------------------------------------------
# 13. Sanitized JSON & Markdown Diagnostic Exports
# ---------------------------------------------------------------------------


def test_diagnostic_exports_json_and_markdown_sanitized(strict_client, db_session):
    _, admin_token = _create_user_and_token(
        db_session,
        email="export_admin@parallax.test",
        role=UserRole.ADMIN,
        mfa_enabled=True,
        session_mfa_verified=True,
        token_mfa_verified=True,
    )

    ev = ErrorEventPayload(
        service="email",
        severity="error",
        exception_type="SMTPAuthenticationError",
        message="SMTP auth failed smtp_password=VerySecretMailPass999",
        source_file="app/services/email_service.py",
        function_name="send_transactional_email",
        line_number=58,
        stack_trace="Traceback...\n  password=SecretStackPassword777",
        request_id="export-req-001",
    )
    record_error_sync(ev, db=db_session)

    auth_hdr = {"Authorization": f"Bearer {admin_token}"}

    r_json = strict_client.get("/api/v1/admin/errors/export?format=json", headers=auth_hdr)
    assert r_json.status_code == 200
    assert "application/json" in r_json.headers["content-type"]
    assert 'filename="parallax-errors-export.json"' in r_json.headers["content-disposition"]
    assert "VerySecretMailPass999" not in r_json.text
    assert "SecretStackPassword777" not in r_json.text
    doc = r_json.json()
    assert doc["redaction_applied"] is True
    assert doc["issue_count"] >= 1

    r_md = strict_client.get("/api/v1/admin/errors/export?format=markdown", headers=auth_hdr)
    assert r_md.status_code == 200
    assert "text/markdown" in r_md.headers["content-type"]
    assert 'filename="parallax-errors-export.md"' in r_md.headers["content-disposition"]
    assert "# Parallax Diagnostic Error Export" in r_md.text
    assert "VerySecretMailPass999" not in r_md.text
    assert "SecretStackPassword777" not in r_md.text


# ---------------------------------------------------------------------------
# 14. Database Migration 0006 Round-Trip
# ---------------------------------------------------------------------------


def test_alembic_migration_0006_upgrade_and_downgrade(tmp_path):
    db_file = tmp_path / "alembic_test.db"
    db_url = f"sqlite:///{db_file}"

    # Pre-create users table + stamp at 0005 so migration 0006 can run cleanly on SQLite
    engine = create_engine(db_url)
    Base.metadata.tables["users"].create(bind=engine)
    engine.dispose()

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    old_db_url = settings.DATABASE_URL
    settings.DATABASE_URL = db_url
    try:
        command.stamp(cfg, "0005_mfa_session_and_pending_secret")
        command.upgrade(cfg, "head")

        check_eng = create_engine(db_url)
        insp = inspect(check_eng)
        tables = set(insp.get_table_names())
        assert {"error_issues", "error_occurrences", "error_status_history"}.issubset(tables)
        issue_cols = {c["name"] for c in insp.get_columns("error_issues")}
        assert {"fingerprint", "occurrence_count", "reopened_count", "source_file", "last_request_id"}.issubset(
            issue_cols
        )
        check_eng.dispose()

        command.downgrade(cfg, "0005_mfa_session_and_pending_secret")
        check_eng2 = create_engine(db_url)
        tables_after_down = set(inspect(check_eng2).get_table_names())
        assert "error_issues" not in tables_after_down
        assert "error_occurrences" not in tables_after_down
        assert "error_status_history" not in tables_after_down
        check_eng2.dispose()

        # Re-upgrade to confirm idempotency
        command.upgrade(cfg, "head")
    finally:
        settings.DATABASE_URL = old_db_url


# ---------------------------------------------------------------------------
# 15. Non-Intrusive Service Integration Hooks
# ---------------------------------------------------------------------------


def test_service_decorator_captures_unexpected_and_skips_http_exceptions(monkeypatch):
    recorded = []

    def fake_capture(exc, **kwargs):
        recorded.append((type(exc).__name__, kwargs["service"], kwargs.get("error_code")))
        return {"queued": True}

    monkeypatch.setattr("app.services.error_monitoring.capture_exception", fake_capture)

    @capture_service_errors("matching", error_code="ARTICLE_MATCHING_ERROR")
    def _failing_service(mode: str):
        if mode == "http":
            raise HTTPException(status_code=404, detail="Article not found")
        raise RuntimeError("Unexpected vector dimension crash")

    with pytest.raises(HTTPException):
        _failing_service("http")
    assert len(recorded) == 0  # Expected 404 is NOT captured as an internal error

    with pytest.raises(RuntimeError):
        _failing_service("boom")
    assert recorded == [("RuntimeError", "matching", "ARTICLE_MATCHING_ERROR")]


def test_email_and_google_oauth_service_hooks_capture_errors(strict_client, monkeypatch):
    from app.services.email_service import EmailDeliveryError, send_transactional_email

    captured = []

    def fake_capture(exc, **kwargs):
        captured.append((kwargs.get("service"), kwargs.get("error_code"), type(exc).__name__))
        return {"queued": True}

    monkeypatch.setattr("app.services.error_monitoring.capture_exception", fake_capture)

    # 1. Email delivery SMTP failure hook
    monkeypatch.setattr(settings, "SMTP_HOST", "smtp.invalid.local")
    monkeypatch.setattr(settings, "SMTP_FROM_EMAIL", "noreply@parallax.test")

    class _FailSMTP:
        def __init__(self, *args, **kwargs):
            raise ConnectionRefusedError("SMTP refused")

    monkeypatch.setattr("app.services.email_service.smtplib.SMTP", _FailSMTP)
    with pytest.raises(EmailDeliveryError):
        send_transactional_email("user@parallax.test", "Test", "Body")

    # 2. Google OAuth invalid token hook
    monkeypatch.setattr(settings, "GOOGLE_CLIENT_ID", "1234567890-testclient.apps.googleusercontent.com")

    def _fail_verify(*args, **kwargs):
        raise ValueError("Invalid token signature")

    monkeypatch.setattr("app.api.v1.endpoints.auth.verify_google_id_token", _fail_verify)
    r_google = strict_client.post(
        "/api/v1/auth/google",
        json={"credential": "bad-token-value-with-sufficient-length-1234567890"},
    )
    assert r_google.status_code == 401

    assert ("email", "SMTP_DELIVERY_FAILED", "ConnectionRefusedError") in captured
    assert ("google_oauth", "GOOGLE_ID_TOKEN_INVALID", "ValueError") in captured
