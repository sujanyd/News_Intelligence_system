# Parallax Centralized Error Monitoring — API Contract (v1)

**Owner:** Person A (Backend & Database)  
**Consumer:** Person B (Frontend Admin Error Monitoring Dashboard & Telemetry Reporter)  
**Branch:** `feature/error-monitoring-backend` (based on `fix/parallax-phase1-critical` @ `a62ea1b`)  
**Base Prefix:** `/api/v1` *(compatibility mount `/api` also active per repository convention)*

---

## 1. Correlation Headers & Global Conventions

| Header | Direction | Format / Rule |
| :--- | :--- | :--- |
| `X-Request-ID` | Request & Response | Optional client-supplied correlation ID (`^[A-Za-z0-9._-]{1,64}$`). Invalid or missing values are replaced server-side with a fresh UUID4. Always echoed back in response headers and included in error JSON responses (`request_id`) and persisted error occurrences. |
| `Authorization` | Request | `Bearer <access_token>` required on all `/api/v1/admin/errors/*` endpoints. |
| `X-CSRF-Token` | Request | Standard double-submit CSRF header when refreshing sessions via HttpOnly cookie. |
| `Retry-After` | Response (`429`) | Seconds until rate limit window resets. |

### Shared Error Response Format
Ordinary/public callers receive safe, redacted messages with a correlation ID (never raw tracebacks or secrets in production):
```json
{
  "detail": "An internal server error occurred.",
  "request_id": "6f8c2d94-1f1a-4b11-94c8-2f1074284e0a"
}
```
Validation errors return HTTP `422` (`{"detail": [{"loc": [...], "msg": "...", "type": "..."}]}`).  
Unauthorized returns HTTP `401`; non-admin or unverified-MFA admin returns HTTP `403`; missing issue returns HTTP `404`; oversized telemetry returns HTTP `413`; rate-limited returns HTTP `429`.

---

## 2. Shared Enums

### `ErrorSeverity`
`"debug" | "info" | "warning" | "error" | "critical"`

### `ErrorIssueStatus`
`"open" | "acknowledged" | "investigating" | "resolved" | "ignored" | "reopened"`

### `ErrorService`
`"api" | "frontend" | "rss_ingestion" | "scheduler" | "content_extraction" | "database" | "qdrant" | "embeddings" | "matching" | "stories_events" | "nlp" | "llm" | "ai_detection" | "political_signals" | "comparison" | "reporting" | "auth" | "google_oauth" | "email" | "unknown"`

### `ErrorExportFormat`
`"json" | "markdown"`

---

## 3. Public / Authenticated Telemetry Endpoint

### 3.1 `POST /api/v1/telemetry/frontend-errors`
Accepts untrusted client-side runtime errors, unhandled promise rejections, React `ErrorBoundary` crashes, and failed API call diagnostics from the browser.

- **Auth:** Optional (`get_current_user_optional` — works for both guest and signed-in users; attaches `user_id` if authenticated, never exposes private user PII).
- **Rate Limit:** `TELEMETRY_RATE_LIMIT_PER_MINUTE` (default `30` requests/min per client IP → `429` with `Retry-After`).
- **Payload Size Limit:** `16,384` bytes (`16 KB`) max body (`413 Payload Too Large` if exceeded).
- **Sanitization:** Backend strips HTML/script tags, redacts secrets/JWTs/passwords/API keys/cookies, validates URL schemes, truncates oversized stacks, and rejects unknown fields (`extra="forbid"`).

#### Request Body (`FrontendErrorTelemetryRequest`)
```json
{
  "message": "TypeError: Cannot read properties of undefined (reading 'title')",
  "exception_type": "TypeError",
  "error_code": "REACT_RENDER_ERROR",
  "severity": "error",
  "source_file": "src/pages/Articles.jsx",
  "function_name": "ArticleRow",
  "line_number": 142,
  "stack_trace": "TypeError: Cannot read properties...\n    at ArticleRow (src/pages/Articles.jsx:142:18)",
  "route": "/#/articles",
  "component_stack": "in ArticleRow\n    in Articles",
  "request_id": "6f8c2d94-1f1a-4b11-94c8-2f1074284e0a",
  "release": "0.1.0",
  "browser_info": "Chrome 131 / macOS",
  "http_status": 500,
  "api_endpoint": "/api/v1/articles",
  "metadata": {
    "viewport": "1440x900"
  }
}
```
| Field | Type | Required | Constraints |
| :--- | :--- | :---: | :--- |
| `message` | `string` | **Yes** | `min_length=1`, `max_length=1000` |
| `exception_type` | `string` | No | default `"FrontendError"`, `max_length=150` |
| `error_code` | `string` | No | `max_length=100` |
| `severity` | `ErrorSeverity` | No | default `"error"` |
| `source_file` | `string` | No | `max_length=512` |
| `function_name` | `string` | No | `max_length=255` |
| `line_number` | `int` | No | `>= 1`, `<= 1_000_000` |
| `stack_trace` | `string` | No | `max_length=8000` |
| `route` | `string` | No | `max_length=512` |
| `component_stack` | `string` | No | `max_length=4000` |
| `request_id` | `string` | No | `max_length=64` (correlates with backend `X-Request-ID`) |
| `release` | `string` | No | `max_length=64` |
| `browser_info` | `string` | No | `max_length=255` |
| `http_status` | `int` | No | `100..599` |
| `api_endpoint` | `string` | No | `max_length=512` |
| `metadata` | `object` | No | Max 20 keys; sanitized & redacted recursively |

#### Response (`202 Accepted` — `FrontendErrorTelemetryResponse`)
```json
{
  "accepted": true,
  "issue_id": 42,
  "fingerprint": "a3f1...9c82",
  "request_id": "6f8c2d94-1f1a-4b11-94c8-2f1074284e0a",
  "status": "open"
}
```
*(Note: If the database is temporarily unavailable and fallback structured logging handled the event, `accepted: true`, `issue_id: null`, `status: "queued_fallback"`.)*

---

## 4. Admin Error Monitoring Endpoints

**Authorization on ALL `/api/v1/admin/errors/*` routes:**  
Requires `Depends(require_admin)` — valid Bearer JWT + active non-revoked session + `ADMIN` role + verified TOTP MFA when `user.mfa_enabled == true`. Ordinary `USER` receives `403`; unauthenticated receives `401`.

### 4.1 `GET /api/v1/admin/errors/summary`
High-level KPIs for the Admin Error Monitoring dashboard header.
- **Query Params:** `hours` (`int`, default `24`, range `1..720`).
- **Response (`200 OK` — `ErrorSummaryResponse`):**
```json
{
  "window_hours": 24,
  "total_issues": 18,
  "open_issues": 7,
  "reopened_issues": 2,
  "resolved_issues": 8,
  "ignored_issues": 1,
  "critical_open_issues": 2,
  "occurrences_in_window": 143,
  "affected_services_count": 5,
  "severity_breakdown": {
    "critical": 2,
    "error": 11,
    "warning": 5,
    "info": 0,
    "debug": 0
  },
  "status_breakdown": {
    "open": 7,
    "acknowledged": 0,
    "investigating": 0,
    "resolved": 8,
    "ignored": 1,
    "reopened": 2
  },
  "top_issues": [
    {
      "id": 12,
      "fingerprint": "9f2a...",
      "service": "rss_ingestion",
      "severity": "error",
      "status": "open",
      "error_code": "RSS_HTTP_404",
      "exception_type": "RuntimeError",
      "title": "HTTP error 404: Permanent error, not retrying",
      "occurrence_count": 48,
      "first_seen_at": "2026-12-22T08:00:00Z",
      "last_seen_at": "2026-12-23T03:00:00Z"
    }
  ]
}
```

### 4.2 `GET /api/v1/admin/errors/trends`
Time-bucketed error occurrence counts for dashboard charts.
- **Query Params:**
  - `hours` (`int`, default `24`, range `1..720`)
  - `bucket` (`"hour" | "day"`, default `"hour"`)
  - `service` (`ErrorService`, optional)
  - `severity` (`ErrorSeverity`, optional)
- **Response (`200 OK` — `ErrorTrendsResponse`):**
```json
{
  "window_hours": 24,
  "bucket": "hour",
  "service": null,
  "severity": null,
  "points": [
    {
      "bucket_start": "2026-12-23T01:00:00Z",
      "total": 14,
      "critical": 1,
      "error": 10,
      "warning": 3
    }
  ]
}
```

### 4.3 `GET /api/v1/admin/errors/services`
Per-service error breakdown showing active issues and recent occurrence volume.
- **Query Params:** `hours` (`int`, default `24`, range `1..720`).
- **Response (`200 OK` — `ErrorServicesResponse`):**
```json
{
  "window_hours": 24,
  "services": [
    {
      "service": "rss_ingestion",
      "total_issues": 4,
      "open_issues": 2,
      "critical_open_issues": 0,
      "occurrences_in_window": 32,
      "last_error_at": "2026-12-23T03:00:00Z"
    }
  ]
}
```

### 4.4 `GET /api/v1/admin/errors/issues`
Paginated, filterable list of grouped error issues.
- **Query Params:**
  - `status` (`ErrorIssueStatus`, optional)
  - `severity` (`ErrorSeverity`, optional)
  - `service` (`ErrorService`, optional)
  - `search` (`string`, optional, `max_length=120` — matches `title`, `exception_type`, `error_code`, `source_file`, `function_name`, `fingerprint`)
  - `release` (`string`, optional, `max_length=64`)
  - `sort_by` (`"last_seen_at" | "first_seen_at" | "occurrence_count" | "severity"`, default `"last_seen_at"`)
  - `sort_order` (`"desc" | "asc"`, default `"desc"`)
  - `skip` (`int`, default `0`, `>= 0`)
  - `limit` (`int`, default `25`, `1..100`)
- **Response (`200 OK` — `ErrorIssueListResponse`):**
```json
{
  "total": 42,
  "skip": 0,
  "limit": 25,
  "items": [
    {
      "id": 12,
      "fingerprint": "9f2a...",
      "service": "rss_ingestion",
      "severity": "error",
      "status": "open",
      "error_code": "RSS_FETCH_ERROR",
      "exception_type": "RuntimeError",
      "title": "HTTP error 404: Permanent error",
      "sanitized_message": "HTTP error 404: Permanent error, not retrying",
      "source_file": "app/services/rss_ingestion.py",
      "function_name": "fetch_and_parse_feed",
      "line_number": 355,
      "release": "0.1.0",
      "environment": "production",
      "occurrence_count": 48,
      "reopened_count": 0,
      "first_seen_at": "2026-12-22T08:00:00Z",
      "last_seen_at": "2026-12-23T03:00:00Z",
      "resolved_at": null,
      "last_request_id": "6f8c2d94-1f1a-4b11-94c8-2f1074284e0a"
    }
  ]
}
```

### 4.5 `GET /api/v1/admin/errors/issues/{id}`
Full detail for a single grouped issue including latest sanitized stack trace, status/note history, and recent occurrences preview.
- **Response (`200 OK` — `ErrorIssueDetailResponse`):** All fields of `ErrorIssueSummary` plus:
```json
{
  "latest_stack_trace": "Traceback (most recent call last):\n  File \"app/services/rss_ingestion.py\", line 355...",
  "latest_occurrence": { "...": "ErrorOccurrenceResponse" },
  "status_history": [
    {
      "id": 7,
      "issue_id": 12,
      "from_status": "open",
      "to_status": "investigating",
      "changed_by_user_id": 1,
      "changed_by_email": "admin@parallax.news",
      "note": "Investigating Reuters feed URL migration",
      "is_automated": false,
      "created_at": "2026-12-23T03:10:00Z"
    }
  ]
}
```

### 4.6 `GET /api/v1/admin/errors/issues/{id}/occurrences`
Paginated individual occurrences belonging to an issue.
- **Query Params:** `skip` (`int`, default `0`, `>= 0`), `limit` (`int`, default `20`, `1..100`), `request_id` (`string`, optional).
- **Response (`200 OK` — `ErrorOccurrenceListResponse`):**
```json
{
  "issue_id": 12,
  "total": 48,
  "skip": 0,
  "limit": 20,
  "items": [
    {
      "id": 501,
      "issue_id": 12,
      "request_id": "6f8c2d94-1f1a-4b11-94c8-2f1074284e0a",
      "severity": "error",
      "service": "rss_ingestion",
      "error_code": "RSS_FETCH_ERROR",
      "exception_type": "RuntimeError",
      "sanitized_message": "HTTP error 404: Permanent error",
      "stack_trace": "Traceback...",
      "source_file": "app/services/rss_ingestion.py",
      "function_name": "fetch_and_parse_feed",
      "line_number": 355,
      "http_method": "POST",
      "http_path": "/api/v1/admin/ingestion/run",
      "http_status": 500,
      "user_id": 1,
      "release": "0.1.0",
      "environment": "production",
      "context_json": {"feed_name": "Reuters"},
      "occurred_at": "2026-12-23T03:00:00Z"
    }
  ]
}
```

### 4.7 `PATCH /api/v1/admin/errors/issues/{id}/status`
Transition an issue's workflow status (`open`, `acknowledged`, `investigating`, `resolved`, `ignored`, `reopened`) with optional note. Audited in both `error_status_history` and `admin_audit_logs`.
- **Request Body (`ErrorIssueStatusUpdateRequest`):**
```json
{
  "status": "resolved",
  "note": "Replaced deprecated RSS feed URL and verified ingestion."
}
```
- **Response (`200 OK`):** Updated `ErrorIssueDetailResponse`.

### 4.8 `POST /api/v1/admin/errors/issues/{id}/notes`
Attach an investigation note to an issue without changing its status (recorded in `error_status_history` with `from_status == to_status` and in `admin_audit_logs`).
- **Request Body (`ErrorIssueNoteCreateRequest`):**
```json
{
  "note": "Reproduced on staging; waiting for upstream publisher recovery."
}
```
- **Response (`201 Created` — `ErrorStatusHistoryResponse`):** Newly created history/note record.

### 4.9 `GET /api/v1/admin/errors/export`
Download sanitized diagnostic export in JSON or Markdown format (strictly redacted; zero secrets or private user data).
- **Query Params:**
  - `format` (`"json" | "markdown"`, default `"json"`)
  - `status` (`ErrorIssueStatus`, optional)
  - `severity` (`ErrorSeverity`, optional)
  - `service` (`ErrorService`, optional)
  - `issue_id` (`int`, optional — export a single issue with its recent occurrences)
  - `limit` (`int`, default `50`, `1..200`)
- **Response (`200 OK`):**
  - `format=json` → `Content-Type: application/json`, `Content-Disposition: attachment; filename="parallax-errors-export.json"`
  - `format=markdown` → `Content-Type: text/markdown; charset=utf-8`, `Content-Disposition: attachment; filename="parallax-errors-export.md"`

### 4.10 `GET /api/v1/admin/errors/health`
Unified reliability & observability status across PostgreSQL, Qdrant, RSS scheduler, error-monitoring ingestion pipeline, and active critical error counts (requires zero Docker socket or root privileges).
- **Response (`200 OK` — `ErrorMonitoringHealthResponse`):**
```json
{
  "status": "healthy",
  "checked_at": "2026-12-23T03:25:00Z",
  "release": "0.1.0",
  "environment": "production",
  "components": {
    "database": {"healthy": true, "detail": "ok"},
    "qdrant": {"healthy": true, "detail": "ok"},
    "scheduler": {
      "healthy": true,
      "enabled": true,
      "is_running": true,
      "last_run_status": "success",
      "last_run_time": "2026-12-23T03:00:00Z"
    },
    "error_pipeline": {
      "healthy": true,
      "queue_size": 0,
      "queue_maxsize": 1000,
      "dropped_events": 0,
      "fallback_logged_events": 0,
      "worker_alive": true
    }
  },
  "error_counts": {
    "critical_open_issues": 0,
    "open_issues": 3,
    "occurrences_last_hour": 2
  },
  "alerts": {
    "active_cooldown_fingerprints": 0,
    "total_alerts_dispatched": 1,
    "total_alerts_deduplicated": 4
  }
}
```
