# Parallax Centralized Error Monitoring — Person A Backend & Database Report

**Role:** Person A (Backend, Database, Security & SRE)  
**Branch:** `feature/error-monitoring-backend`  
**Base Commit:** `a62ea1b` (`fix/parallax-phase1-critical` — preserves all Phase 1 security and functional repairs)  
**Frontend Files Modified:** `0` (strictly coordinated boundary with Person B)  
**Production Deployment / Push Status:** Not merged, not pushed, not deployed (per coordination rules)

---

## 1. Executive Summary

Implemented the complete backend and database layer of Parallax's centralized error monitoring system across 4 focused local commits (`a7b21e3`, `b0e76a9`, `ffa7cc4`, `bb868d0`). The system provides:

- **Relational storage** via 3 new normalized tables (`error_issues`, `error_occurrences`, `error_status_history`) and an idempotent Alembic migration (`0006_error_monitoring_tables`, upgrading cleanly from `0005_mfa_session_and_pending_secret` and rolling back cleanly).
- **Published v1 API contract** (`docs/error-monitoring/API_CONTRACT.md`) covering all 11 endpoints (`1` public/optional-auth frontend telemetry endpoint + `10` admin monitoring endpoints gated by `ADMIN` role and server-side verified MFA).
- **Centralized secret redaction & XSS sanitization** (`app/core/redaction.py`) scrubbing JWTs, Bearer/Basic headers, API keys, DB/Redis URI passwords, `enc:v1:` secrets, sensitive dict keys, `<script>`/`<iframe>` tags, and dangerous URI schemes before persistence, logging, or export.
- **Request-ID tracing & structured JSON logging** (`app/core/tracing.py`, `app/core/security_headers.py`) sanitizing `X-Request-ID` (`^[A-Za-z0-9._-]{1,64}$`), propagating correlation IDs via `ContextVar` across HTTP requests and background scheduler jobs, and returning safe HTTP 500 JSON responses with correlation IDs (never raw tracebacks or secrets).
- **Deterministic SHA-256 fingerprinting & concurrency-safe occurrence counting** (`app/services/error_monitoring.py`) using PostgreSQL `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE` (and serialized commit-scoped locking on SQLite), with automatic reopening of `resolved` issues and automated `error_status_history` entries.
- **Resilient bounded background ingestion queue** with retries, thread-local recursion guard, and structured JSON fallback logging (`parallax.error_fallback`) whenever PostgreSQL is unavailable.
- **Critical error alerting with per-fingerprint deduplication and cooldown windows**, **configurable retention/cleanup with `dry_run` support**, **sanitized JSON/Markdown diagnostic exports**, and **unified infrastructure health reporting** (without Docker socket mounting or root privileges).
- **Non-intrusive error capture hooks** across all 16 specified backend subsystems without modifying business logic.

---

## 2. Git History & Exact Files Changed

### Local Commits on `feature/error-monitoring-backend`

| Commit | Message | Scope |
| :--- | :--- | :--- |
| `a7b21e3` | `docs(error-monitoring): add v1 API contract for Person B integration` | `docs/error-monitoring/API_CONTRACT.md` |
| `b0e76a9` | `feat(db): add error monitoring models and Alembic migration 0006` | `app/core/config.py`, `app/models/error_monitoring.py`, `app/models/__init__.py`, `alembic/versions/0006_error_monitoring_tables.py` |
| `ffa7cc4` | `feat(error-monitoring): implement centralized backend capture, tracing, alerts, exports, and admin APIs` | Core redaction/tracing/rate-limit/middleware, Pydantic schemas, monitoring service, 11 endpoints, `app/main.py`, and 15 service/endpoint hooks |
| `bb868d0` | `test(error-monitoring): add comprehensive backend error monitoring test suite` | `tests/test_error_monitoring.py` |

### New Files Created

1. `docs/error-monitoring/API_CONTRACT.md` — Complete v1 API contract for Person B.
2. `app/models/error_monitoring.py` — SQLAlchemy ORM models (`ErrorIssue`, `ErrorOccurrence`, `ErrorStatusHistory`).
3. `alembic/versions/0006_error_monitoring_tables.py` — Idempotent Alembic migration `0006` (`upgrade` & `downgrade`).
4. `app/core/redaction.py` — Centralized secret redaction and untrusted HTML/scheme sanitization.
5. `app/core/tracing.py` — `ContextVar` request correlation (`trace_context`, `ensure_request_id`, `sanitize_request_id`) and `StructuredJSONFormatter`.
6. `app/schemas/error_monitoring.py` — Strict Pydantic v2 schemas matching the API contract (`extra="forbid"` on request payloads).
7. `app/services/error_monitoring.py` — Traceback extraction, SHA-256 fingerprinting, concurrency-safe persistence, bounded background queue, recursion guard, fallback logger, alert deduplication, retention cleanup, admin analytics, sanitized JSON/Markdown exports, and unified health service.
8. `app/api/v1/endpoints/error_monitoring.py` — All 11 FastAPI routes (`telemetry_router` + `admin_errors_router`).
9. `tests/test_error_monitoring.py` — 16 targeted test cases across all 15 required test categories.

### Existing Backend Files Modified

- `app/core/config.py` — Added `APP_RELEASE`, `ERROR_MONITORING_ENABLED`, `ERROR_QUEUE_MAXSIZE`, `ERROR_RETENTION_DAYS`, `ERROR_ALERT_COOLDOWN_SECONDS`, `ERROR_ALERT_WEBHOOK_URL`, `TELEMETRY_RATE_LIMIT_PER_MINUTE`, `MAX_TELEMETRY_PAYLOAD_BYTES`, and `effective_release`.
- `app/models/__init__.py` — Exported `ErrorIssue`, `ErrorOccurrence`, and `ErrorStatusHistory` for Alembic `Base.metadata`.
- `app/core/security_headers.py` — Validated/sanitized `X-Request-ID`, bound `ContextVar` lifecycle, and added outer middleware unhandled-exception capture returning safe HTTP 500 JSON with `request_id` and security headers (prevents Starlette `BaseHTTPMiddleware` + `debug=True` traceback leaks).
- `app/core/rate_limit.py` — Added per-IP sliding-window rate limiting for `POST /telemetry/frontend-errors` (`TELEMETRY_RATE_LIMIT_PER_MINUTE`, default `30/min` → `429` + `Retry-After`).
- `app/api/v1/router.py` — Mounted `telemetry_router` and `admin_errors_router` (available under `/api/v1` and compatibility `/api`).
- `app/main.py` — Configured structured JSON logging, started/stopped `ErrorMonitoringPipeline` in `lifespan`, and wired centralized unhandled exception capture classifying `SQLAlchemyError` as `database` and other exceptions as `api`.
- Non-intrusive service hooks (business logic unchanged):
  - `app/services/rss_ingestion.py` (`rss_ingestion`)
  - `app/services/scheduler.py` (`scheduler` + `trace_context(service="scheduler")`)
  - `app/services/content_extraction.py` (`content_extraction`)
  - `app/services/vector_db.py` (`qdrant`)
  - `app/services/embedding.py` (`embeddings`, `qdrant`, `llm` for OpenAI/Gemini remote APIs)
  - `app/services/matching.py` (`matching`)
  - `app/services/story_grouping.py` (`stories_events`)
  - `app/services/tone_framing.py` (`nlp`)
  - `app/services/political_signal.py` (`political_signals`)
  - `app/services/ai_detection.py` (`ai_detection`)
  - `app/services/comparison.py` (`comparison`)
  - `app/services/report.py` (`reporting`)
  - `app/services/auth_service.py` (`auth`)
  - `app/api/v1/endpoints/auth.py` (`google_oauth`)
  - `app/services/email_service.py` (`email`)

---

## 3. Database Architecture (`alembic/versions/0006_error_monitoring_tables.py`)

Reuses the single existing PostgreSQL database and links to existing `users` and `admin_audit_logs` tables:

| Table | Purpose | Key Constraints & Indexes |
| :--- | :--- | :--- |
| `error_issues` | Grouped unique error issues keyed by SHA-256 `fingerprint` (`VARCHAR(64)`). Stores `service`, `severity`, `status`, `error_code`, `exception_type`, `title`, `sanitized_message`, `source_file`, `function_name`, `line_number`, `release`, `environment`, `occurrence_count`, `reopened_count`, `first_seen_at`, `last_seen_at`, `resolved_at`, `last_request_id`, `latest_stack_trace`. | `UNIQUE(fingerprint)`, `CHECK(severity IN ...)`, `CHECK(status IN ...)`, `CHECK(occurrence_count >= 1)`, `CHECK(reopened_count >= 0)`, composite indexes `(status, severity, last_seen_at)` and `(service, last_seen_at)`. |
| `error_occurrences` | Individual sanitized error events with `request_id`, HTTP method/path/status, optional `user_id`, redacted `stack_trace`, `context_json`, `occurred_at`. | `FK(issue_id -> error_issues.id ON DELETE CASCADE)`, `FK(user_id -> users.id ON DELETE SET NULL)`, `CHECK(severity IN ...)`, composite indexes `(issue_id, occurred_at)` and `(service, occurred_at)`, index on `request_id`. |
| `error_status_history` | Append-only workflow audit trail for manual status changes, investigation notes, and automated reopenings (`is_automated=True`). | `FK(issue_id -> error_issues.id ON DELETE CASCADE)`, `FK(changed_by_user_id -> users.id ON DELETE SET NULL)`, `CHECK(to_status IN ...)`, composite index `(issue_id, created_at)`. |

All admin status updates and notes are additionally recorded in `admin_audit_logs` (`resource_type="error_issue"`).

---

## 4. API Endpoints Implemented

All routes are documented verbatim in `docs/error-monitoring/API_CONTRACT.md`:

| Method | Path | Auth / Protection | Purpose |
| :--- | :--- | :--- | :--- |
| `POST` | `/api/v1/telemetry/frontend-errors` | Optional Bearer, `30/min` rate limit, `16 KB` body cap (`413`), `extra="forbid"`, XSS + secret sanitization | Ingest browser errors & React `ErrorBoundary` crashes (`202 Accepted`) |
| `GET` | `/api/v1/admin/errors/summary` | `require_admin` (`ADMIN` + verified MFA) | KPI totals, severity/status breakdowns, top active issues |
| `GET` | `/api/v1/admin/errors/trends` | `require_admin` | Hourly or daily time-bucketed occurrence counts |
| `GET` | `/api/v1/admin/errors/services` | `require_admin` | Per-service issue & occurrence breakdown |
| `GET` | `/api/v1/admin/errors/issues` | `require_admin` | Filtered, searchable, sortable, paginated issues list |
| `GET` | `/api/v1/admin/errors/issues/{id}` | `require_admin` | Full issue detail, sanitized stack trace, latest occurrence, status/note history |
| `GET` | `/api/v1/admin/errors/issues/{id}/occurrences` | `require_admin` | Paginated occurrences for an issue (filterable by `request_id`) |
| `PATCH` | `/api/v1/admin/errors/issues/{id}/status` | `require_admin` | Update resolution status (`open`, `acknowledged`, `investigating`, `resolved`, `ignored`, `reopened`) + audit log |
| `POST` | `/api/v1/admin/errors/issues/{id}/notes` | `require_admin` | Add sanitized investigation note (`201 Created`) + audit log |
| `GET` | `/api/v1/admin/errors/export` | `require_admin` | Download redacted JSON (`application/json`) or Markdown (`text/markdown`) diagnostic bundle |
| `GET` | `/api/v1/admin/errors/health` | `require_admin` | Unified DB, Qdrant, RSS scheduler, error pipeline queue, active error counts, and alert counters |

---

## 5. Key Algorithms & Reliability Design

1. **Traceback & Source Location Extraction (`extract_source_location`)**:
   Walks `traceback.extract_tb(exc.__traceback__)` bottom-up, selecting the deepest in-app frame under `app/` (excluding `app/services/error_monitoring.py`), converting to a clean repository-relative path, and redacting secrets from the formatted stack trace.
2. **SHA-256 Error Fingerprinting (`compute_error_fingerprint`)**:
   Normalizes dynamic tokens from the sanitized message (`UUID` → `<uuid>`, ISO timestamps → `<ts>`, hex pointers → `<hex>`, IPv4 → `<ip>`, integers → `<num>`, whitespace collapsed) and hashes `service|exception_type|error_code|source_file|function_name|normalized_message[:240]` using SHA-256 (64-char hex).
3. **Concurrency-Safe Upsert & Single-Reopen Guarantee (`_persist_event_in_session`)**:
   - **PostgreSQL**: Executes `INSERT ... ON CONFLICT (fingerprint) DO NOTHING RETURNING id`. If the fingerprint already exists, acquires a row lock via `SELECT ... FROM error_issues WHERE fingerprint = :fp FOR UPDATE`, atomically increments `occurrence_count`, escalates `severity` if higher, and if `status == "resolved"` transitions to `"reopened"`, increments `reopened_count`, clears `resolved_at`, and inserts an automated `ErrorStatusHistory` entry. Under concurrent recurrence, row locking guarantees exact counts and exactly one automated reopen entry.
   - **SQLite**: Uses a process-local lock spanning the session + commit to prevent read-modify-write lost updates in multi-threaded local/CI runs.
4. **Resilience, Fallback & Recursion Prevention**:
   - Bounded `queue.Queue(maxsize=ERROR_QUEUE_MAXSIZE)` processed by a single daemon worker thread (`parallax-error-monitor-worker`) started/stopped in FastAPI `lifespan`.
   - Independent database sessions (`SessionLocal()`) with bounded retries (`max_retries=2`); on queue saturation or DB outage, emits a single-line redacted JSON event to `parallax.error_fallback` and increments `dropped_events` / `fallback_logged_events`.
   - Thread-local `_capture_guard.active` prevents recursive error capture loops.
5. **Critical Alert Deduplication (`ErrorAlertManager`)**:
   Fires structured alerts (`parallax.alerts` + optional SSRF-validated webhook) on `critical` errors and automated reopenings of `error`/`critical` issues, suppressing duplicate alerts for the same fingerprint within `ERROR_ALERT_COOLDOWN_SECONDS` (default `300s`).
6. **Retention & Cleanup (`cleanup_old_error_records`)**:
   Supports `dry_run=True` (counts eligible rows without deleting) and `dry_run=False` (prunes `error_occurrences` older than `ERROR_RETENTION_DAYS` and `resolved`/`ignored` `error_issues` older than `ERROR_RETENTION_DAYS`, while preserving active open/reopened issues).

---

## 6. Actual Test Execution Results

### Command 1 — New Error Monitoring Test Suite
```bash
PYTHONPATH=. .venv/bin/pytest tests/test_error_monitoring.py -v
```
**Exit Code:** `0`  
**Result:** **`15 passed, 1 skipped, 0 failed`** in `3.01s`.

| Test Case | Category | Status |
| :--- | :--- | :--- |
| `test_source_location_extraction_and_redaction` | Source location + JWT redaction | **PASSED** |
| `test_unhandled_exception_handler_returns_safe_response_and_captures` | Centralized FastAPI 500 capture + safe response | **PASSED** |
| `test_request_id_sanitization_and_context_propagation` | Request correlation + ContextVar + JSON logging | **PASSED** |
| `test_fingerprint_groups_volatile_messages_and_separates_distinct_errors` | SHA-256 grouping & severity escalation | **PASSED** |
| `test_concurrent_occurrence_counting_sqlite` | 20-thread concurrent occurrence counting (SQLite) | **PASSED** |
| `test_concurrent_occurrence_counting_and_reopen_postgres` | 20-thread PG `ON CONFLICT` + `FOR UPDATE` reopen | **SKIPPED** (local PostgreSQL daemon not running) |
| `test_admin_endpoints_rbac_mfa_workflow_and_reopen` | Guest 401, USER 403, unverified-MFA 403, all 10 admin routes, audit logs, auto-reopen | **PASSED** |
| `test_centralized_secret_redaction` | JWT, Bearer, API keys, DB URI, `enc:v1:`, nested keys | **PASSED** |
| `test_telemetry_abuse_prevention` | 16 KB `413`, `extra="forbid"` `422`, XSS stripping, `429` + `Retry-After` | **PASSED** |
| `test_db_failure_fallback_queue_overflow_and_recursion_guard` | DB outage fallback log, queue drop counter, recursion guard | **PASSED** |
| `test_retention_cleanup_dry_run_and_execute` | Dry-run count + destructive prune preserving active issues | **PASSED** |
| `test_alert_deduplication_and_cooldown` | Alert firing, cooldown suppression, post-cooldown re-dispatch | **PASSED** |
| `test_diagnostic_exports_json_and_markdown_sanitized` | JSON & Markdown downloads with zero secret leakage | **PASSED** |
| `test_alembic_migration_0006_upgrade_and_downgrade` | Alembic `0005 -> 0006 -> 0005 -> 0006` round-trip | **PASSED** |
| `test_service_decorator_captures_unexpected_and_skips_http_exceptions` | Non-intrusive service decorator hook | **PASSED** |
| `test_email_and_google_oauth_service_hooks_capture_errors` | `email` SMTP & `google_oauth` token failure hooks | **PASSED** |

### Command 2 — Full Backend Regression Suite
```bash
PYTHONPATH=. .venv/bin/pytest tests/ -q
```
**Exit Code:** `0`  
**Result:** **`346 passed, 4 skipped, 0 failed`** in `9.91s` (the 4 skipped tests are the live-PostgreSQL tests because the local PostgreSQL service was not started on the host during this session; all 331 prior non-PG regression tests + 15 new tests passed with zero regressions).

### Defects Discovered & Fixed During Verification
1. **Redaction lookahead edge case**: `_KV_SECRET_RE` initially matched `token=[REDACTED_JWT]` after `_JWT_RE` ran, leaving a trailing `]`. Fixed with negative lookahead `(?!\[REDACTED)`.
2. **Starlette `BaseHTTPMiddleware` + `debug=True` traceback leak**: `ServerErrorMiddleware` intercepted route exceptions re-raised out of `BaseHTTPMiddleware` before `@application.exception_handler(Exception)` ran. Fixed by catching unhandled exceptions inside `security_and_observability_middleware`, recording them with `request_id`, and returning a safe JSON 500 response with security headers.
3. **SQLite concurrent write race**: Initial lock scope ended before `commit()`, causing lost increments under 10 concurrent threads (`11/20`). Fixed by holding `_sqlite_upsert_lock` across the SQLite transaction commit (`20/20` verified).

---

## 7. Remaining Blockers & Pre-Merge Verification

1. **Live PostgreSQL Execution of `0006` & Concurrent PG Test**: Local PostgreSQL was stopped (`localhost:5433` connection refused) during this run. Before merging to `main`, start PostgreSQL (or run via GitHub Actions PostgreSQL 16 CI container) and execute:
   ```bash
   alembic upgrade head
   PYTHONPATH=. .venv/bin/pytest tests/test_error_monitoring.py -k postgres -v
   ```
2. **Optional External Alert Webhook**: `ERROR_ALERT_WEBHOOK_URL` defaults to empty (alerts log via structured `parallax.alerts` logger). To deliver Slack/Discord/PagerDuty webhooks in staging/production, set `ERROR_ALERT_WEBHOOK_URL` to a public HTTPS endpoint (validated against SSRF).
3. **Periodic Retention Schedule**: `cleanup_old_error_records(db, retention_days=..., dry_run=...)` is implemented and tested; trigger via scheduled cron or admin ops task in deployment according to final retention policy.

---

## 8. Frontend Integration Instructions for Person B

1. **Source of Truth**: Follow `docs/error-monitoring/API_CONTRACT.md` for all 11 endpoint URLs, query parameters, enum values, and JSON shapes.
2. **Browser Telemetry Reporter**:
   - Attach global `window.onerror`, `window.onunhandledrejection`, React `ErrorBoundary`, and failed API response (`>= 500`) hooks.
   - `POST /api/v1/telemetry/frontend-errors` (no auth required; include Bearer token automatically if logged in so `user_id` is linked).
   - Keep payloads strictly under `16 KB`, include only documented fields (unknown keys return `422`), and pass the backend's `X-Request-ID` header value in `request_id` whenever reporting an API failure so frontend & backend errors correlate automatically.
   - Guard against infinite telemetry loops (never report errors thrown by the telemetry request itself, and respect `429 Retry-After`).
3. **Admin Error Monitoring Dashboard**:
   - Use the existing authenticated admin API client (`Authorization: Bearer <access_token>` with verified admin MFA).
   - Wire dashboard cards to `GET /api/v1/admin/errors/summary`, charts to `GET /api/v1/admin/errors/trends` & `GET /api/v1/admin/errors/services`, issue table to `GET /api/v1/admin/errors/issues`, detail drawer/page to `GET /api/v1/admin/errors/issues/{id}` & `/occurrences`, status controls to `PATCH /api/v1/admin/errors/issues/{id}/status`, notes form to `POST /api/v1/admin/errors/issues/{id}/notes`, export buttons to `GET /api/v1/admin/errors/export?format=json|markdown`, and health panel to `GET /api/v1/admin/errors/health`.
   - Render all error messages and stack traces as plain text (never `dangerouslySetInnerHTML`) as defense-in-depth alongside backend sanitization.
