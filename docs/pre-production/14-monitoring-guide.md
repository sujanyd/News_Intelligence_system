# 14 — Production Monitoring & Observability Guide

## 1. Health & Readiness Endpoints
| Endpoint | Auth | Purpose | Public Information Exposed |
| --- | --- | --- | --- |
| `GET /health/live` | Public | Container liveness probe | `{"status": "alive"}` only |
| `GET /health/ready` | Public | Load-balancer readiness probe (checks DB `SELECT 1` + Qdrant client) | `{"status": "ready"\|"degraded", "database": "ok", "vector_store": "ok"}` (never leaks DB URLs or versions) |
| `GET /health` | Public | Legacy health contract | `status`, `app_name`, `environment`, `version` |
| `GET /api/v1/admin/diagnostics` | **ADMIN only** | Detailed runtime metrics (`uptime_seconds`, `total_requests`, `error_4xx`, `error_5xx`, `auth_failures`, `p50`/`p95`/`p99` latency ms), DB table count, Qdrant vector count, scheduler status | Restricted to authenticated Admins; zero raw secrets/passwords |

## 2. Structured Request Logging & Tracing
- Every HTTP response carries `X-Request-ID` (propagated if sent by reverse proxy or generated via UUID4).
- `app/core/security_headers.py` logs sanitized structured entries (`request_id`, `method`, `path`, `status`, `latency_ms`) — **never** logs `Authorization`, `Cookie`, passwords, or raw tokens.
- `AdminAuditLog` records `request_id` alongside `actor_user_id`, `action`, `resource_type`, `resource_id`, `sanitized_change_summary`, and `ip_address`.

## 3. Recommended Alert Thresholds (Configure in Staging/Production Monitoring Stack)
> **Status Note:** Alerting rules below are **not yet wired** to an external pager/notification service (Sentry, Prometheus/Alertmanager, UptimeRobot, or Datadog). Do not treat alerts as operational until test delivery is verified in staging.

| Metric | Warning Threshold | Critical Threshold |
| --- | --- | --- |
| `/health/ready` non-200 | 2 consecutive failures | 3 consecutive failures (1 min) |
| HTTP 5xx error rate | `> 0.5%` over 5 min | `> 1.0%` over 5 min |
| API p95 latency (read endpoints) | `> 500 ms` | `> 1500 ms` |
| Auth failure spike (`401`/`429` on `/auth/*`) | `> 30/min` | `> 100/min` |
| Failed RSS ingestion jobs (`failed_jobs_24h`) | `> 2` in 24h | All feeds failing |
| Daily AI quota consumption | `> 75%` of `AI_DAILY_GLOBAL_QUOTA` | `>= 95%` |
