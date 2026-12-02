# 03 — API Authorization & RBAC Permission Matrix

## 1. Roles & Dependencies
- **Guest** — Unauthenticated visitor (`Authorization` omitted).
- **USER** — Authenticated standard analyst (`get_current_user`, `account_status == active`, active unrevoked `sid`).
- **Owner / Non-Owner** — For `/api/v1/workspace/*`, every query and mutation enforces `user_id == current_user.id`.
- **Suspended User** — Immediately rejected with `403` (or `401` due to revoked sessions) across all protected routes.
- **ADMIN** — Authenticated administrator (`require_admin`, enforcing `role == ADMIN` + `mfa_verified` if MFA is enabled).

## 2. Complete Endpoint Permission Matrix

| Endpoint Group / Route | Method(s) | Guest | USER (Own) | USER (Other's Data) | Suspended | ADMIN | Backend Guard |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `/`, `/health`, `/health/live`, `/health/ready` | GET | 200 | 200 | N/A | 200 | 200 | Public (minimal telemetry only) |
| `/api/v1/auth/config`, `/register`, `/login`, `/refresh`, `/logout`, `/forgot-password`, `/reset-password`, `/verify-email`, `/mfa/verify` | GET/POST | Allowed | Allowed | N/A | Blocked on login/refresh (403) | Allowed | Rate-limited + CSRF on cookie refresh/logout |
| `/api/v1/auth/google` | POST | 503 (disabled) / Verified JWT only | Same | N/A | 403 | Same (MFA enforced) | `verify_google_id_token` + no auto-takeover |
| `/api/v1/auth/me`, `/sessions`, `/logout-all`, `/change-password`, `/resend-verification`, `/mfa/setup`, `/mfa/enable`, `/mfa/disable`, `/google/link` | GET/POST | 401 | 200 | N/A | 401/403 | 200 | `get_current_user` |
| `/api/v1/dashboard/summary`, `/articles`, `/articles/{id}`, `/stories*`, `/events*`, `/sources`, `/sources/{id}`, `/comparisons`, `/reports`, `/similarity/*`, `/matches/*`, `/ingestion/feeds`, `/ingestion/scheduler/status` | GET | 200 | 200 | N/A | 200 | 200 | Public news intelligence read endpoints |
| `/api/v1/articles/{id}/extract`, `tone-framing/analyze`, `political-signals/analyze`, `ai-detection/analyze`, `/embeddings/generate`, `/comparisons`, `/reports/generate` | POST | Rate-limited + Global AI quota | Rate-limited + Per-user AI quota | N/A | 401/403 (if token sent) | Rate-limited + Quota | `rate_limit_middleware` + `check_and_log_ai_usage` |
| `/api/v1/sources` | POST | **401** | **403** | N/A | **401/403** | **201** | `require_admin_for_ops` + SSRF check |
| `/api/v1/ingestion/run`, `/api/v1/ingestion/scheduler/trigger` | POST | **401** | **403** | N/A | **401/403** | **200** | `require_admin_for_ops` |
| `/api/v1/workspace/preferences`, `/profile`, `/bookmarks*`, `/collections*`, `/notes*`, `/feedback*`, `/export`, `/account` | GET/POST/PUT/DELETE | **401** | **200/201** | **404 / Empty** | **401/403** | Own data ONLY (no access to others' private notes) | `get_current_user` + `user_id == current_user.id` |
| `/api/v1/admin/overview`, `/diagnostics`, `/users`, `/users/{id}`, `/users/{id}/revoke-sessions`, `/ingestion/jobs`, `/ingestion/run`, `/ai-usage`, `/settings`, `/settings/{key}`, `/audit-logs`, `/feedback`, `/feedback/{id}/resolve` | GET/POST/PUT | **401** | **403** | N/A | **401/403** | **200** | `require_admin` + Audit Log |

## 3. Critical Privilege Protections Verified
1. **No self-promotion:** Public registration rejects `role` field (`422`) and always writes `UserRole.USER`.
2. **Last active admin protection:** Demoting, suspending, or deleting the sole remaining active `ADMIN` fails with `400 Bad Request`.
3. **Immediate revocation on suspension or demotion:** `PUT /api/v1/admin/users/{id}` calls `AuthService.revoke_all_user_sessions` whenever suspending a user or demoting an admin.
4. **First-admin bootstrap:** Managed strictly via CLI (`scripts/bootstrap_admin.py`) with interactive `getpass` prompt — zero hardcoded credentials in source code or public routes.
