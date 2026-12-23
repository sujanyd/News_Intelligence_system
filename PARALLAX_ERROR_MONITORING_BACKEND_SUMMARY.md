# Parallax Error Monitoring — Person A Backend Summary (Handoff)

- **Branch:** `feature/error-monitoring-backend` (branched from `fix/parallax-phase1-critical` @ `a62ea1b`)
- **Commits:** `a7b21e3` (API contract), `b0e76a9` (ORM + Alembic `0006`), `ffa7cc4` (core services, tracing, redaction, alerts, exports, 11 endpoints, 16-subsystem hooks), `bb868d0` (16-test backend suite)
- **Boundary Integrity:** `0` frontend files touched; not merged, not pushed, not deployed.

## Implemented Components

1. **Database (`app/models/error_monitoring.py`, `alembic/versions/0006_error_monitoring_tables.py`)**:
   - Tables: `error_issues`, `error_occurrences`, `error_status_history` (with FK cascades, severity/status check constraints, unique `fingerprint`, composite time-series indexes).
   - Migration `0006_error_monitoring_tables` revises `0005_mfa_session_and_pending_secret`; tested `0005 -> 0006 -> 0005 -> 0006`.
2. **API Contract (`docs/error-monitoring/API_CONTRACT.md`) & Endpoints (`app/api/v1/endpoints/error_monitoring.py`)**:
   - `POST /api/v1/telemetry/frontend-errors` (`202`, optional auth, `30/min` rate limit, `16 KB` cap → `413`, `extra="forbid"` → `422`, XSS + secret sanitization).
   - 10 `ADMIN` + verified-MFA endpoints under `/api/v1/admin/errors`: `summary`, `trends`, `services`, `issues`, `issues/{id}`, `issues/{id}/occurrences`, `PATCH issues/{id}/status`, `POST issues/{id}/notes`, `export` (`json` | `markdown`), `health`.
   - All admin status changes & notes write to both `error_status_history` and `admin_audit_logs`.
3. **Security, Tracing & Reliability (`app/core/redaction.py`, `app/core/tracing.py`, `app/core/security_headers.py`, `app/services/error_monitoring.py`)**:
   - Centralized redaction for JWTs, Bearer/Basic auth, API keys, DB/Redis URI passwords, `enc:v1:` secrets, sensitive dict keys, and HTML/script/scheme XSS payloads.
   - `X-Request-ID` validated against `^[A-Za-z0-9._-]{1,64}$`, echoed in headers, propagated via `ContextVar` into services and RSS scheduler runs, and returned on safe HTTP 500 JSON responses (zero traceback/secret leaks).
   - SHA-256 fingerprinting with dynamic-value normalization, concurrency-safe PostgreSQL `ON CONFLICT DO NOTHING` + `FOR UPDATE` upsert (and commit-locked SQLite path), and automatic reopening of `resolved` issues (`reopened_count += 1`, automated `error_status_history`).
   - Bounded background queue (`ERROR_QUEUE_MAXSIZE=1000`), independent DB transactions with retries, thread-local recursion guard, structured fallback logging (`parallax.error_fallback`) on DB failure, critical alert deduplication with `ERROR_ALERT_COOLDOWN_SECONDS=300`, and `cleanup_old_error_records(..., dry_run=True|False)`.
4. **Service Instrumentation (16 Subsystems, Zero Business Logic Changes)**:
   - Wired across `api`, `database`, `frontend`, `rss_ingestion`, `scheduler`, `content_extraction`, `qdrant`, `embeddings`, `matching`, `stories_events`, `nlp`, `llm`, `ai_detection`, `political_signals`, `comparison`, `reporting`, `auth`, `google_oauth`, and `email`.

## Verification Results

- `PYTHONPATH=. .venv/bin/pytest tests/test_error_monitoring.py -v` → **`15 passed, 1 skipped, 0 failed`** (`3.01s`).
- `PYTHONPATH=. .venv/bin/pytest tests/ -q` → **`346 passed, 4 skipped, 0 failed`** (`9.91s`).
- **Remaining Verification Item:** Local PostgreSQL daemon was stopped (`localhost:5433` refused), so the 4 live-PostgreSQL tests (including `test_concurrent_occurrence_counting_and_reopen_postgres`) were skipped locally and should be verified against a running PostgreSQL 16 instance (or GitHub Actions CI) alongside `alembic upgrade head` prior to merge.

## Person B Integration Quickstart

- Read `docs/error-monitoring/API_CONTRACT.md` for exact request/response schemas and enums.
- Send browser errors to `POST /api/v1/telemetry/frontend-errors` (under `16 KB`, exact allowed keys only, echo backend `X-Request-ID` in `request_id` on failed API calls, ignore errors from the telemetry call itself).
- Build Admin Error Monitoring views against `/api/v1/admin/errors/*` using the existing MFA-verified admin Bearer auth client; render error text and stack traces as plain text only.
