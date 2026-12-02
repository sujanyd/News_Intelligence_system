# 05 — User Portal & Admin Portal Verification Report

## 1. Admin Portal (`frontend/src/pages/AdminPortal.jsx` + `app/api/v1/endpoints/admin.py`)

| Feature | Status | Verification Evidence |
| --- | --- | --- |
| Live Dashboard Metrics & Telemetry | **VERIFIED** | Removed hardcoded "Connected on port 5432 / 36 tables" text; now renders live `database_dialect`, `database_table_count`, `qdrant_status`, `qdrant_vector_count`, `embedding_provider`, `scheduler_running`, `google_oauth_enabled`, `email_delivery_configured` from `GET /api/v1/admin/overview`. Verified by `AuthAndPortals.test.jsx`. |
| User Listing & Search | **VERIFIED** | `GET /api/v1/admin/users?search=&role=&account_status=` wired to search input in Admin Portal. |
| Account Activation / Suspension | **VERIFIED** | Confirmation prompt + `PUT /api/v1/admin/users/{id}` + automatic session revocation + audit log entry. |
| Role Promotion / Demotion | **VERIFIED** | Confirmation prompt + last-active-admin guard (`400`) + automatic session revocation on demotion + audit log. |
| Session Revocation | **VERIFIED** | `POST /api/v1/admin/users/{id}/revoke-sessions` wired with confirmation + audit log. |
| Manual Ingestion & Persistent Job History | **VERIFIED** | `POST /api/v1/admin/ingestion/run` and `GET /api/v1/admin/ingestion/jobs` wired to Ingestion Jobs tab; `rss_ingestion.py` persists `IngestionJobRun` rows on success & failure. |
| System Settings & Maintenance Mode | **VERIFIED** | `GET /api/v1/admin/settings` and `PUT /api/v1/admin/settings/{key}` audited and wired in Settings tab. |
| AI Usage & Cost Quotas | **VERIFIED** | `GET /api/v1/admin/ai-usage` surfaces daily global/user quota caps, daily request counts, and estimated cost from `ai_usage_logs`. |
| Immutable Audit Logs | **VERIFIED** | Records `actor_user_id`, `action`, `resource_type`, `resource_id`, `sanitized_change_summary`, `ip_address`, `request_id`. |
| Feedback Triage | **VERIFIED** | Lists pending user feedback/removal requests and resolves with editorial notes. |

## 2. User Portal (`frontend/src/pages/UserWorkspace.jsx` + `app/api/v1/endpoints/workspace.py`)

| Feature | Status | Verification Evidence |
| --- | --- | --- |
| Auth Gate (Locked State) | **VERIFIED** | Unauthenticated users see locked state with Sign In redirect (`AuthAndPortals.test.jsx`); backend enforces `401`. |
| Bookmarks (View / Navigate / Remove) | **VERIFIED** | Fixed `Article.publisher` bug; supports viewing publisher, opening article intelligence, and deletion. |
| Research Collections (Create / List / Delete) | **VERIFIED** | Supports creating named/described folders, listing article counts, updating, and deleting with confirmation. |
| Private Notes (List / Delete) | **VERIFIED** | `GET /api/v1/workspace/notes` and `DELETE /api/v1/workspace/notes/{id}` scoped strictly to owner. |
| Discrepancy & Removal Feedback | **VERIFIED** | Supports submitting framing/grouping/duplicate/publisher removal reports and viewing editorial resolution status. |
| Profile & Preferences | **VERIFIED** | Display name updates (`PUT /workspace/profile`) and personalization/notification toggles (`PUT /workspace/preferences`). |
| TOTP MFA Enrollment | **VERIFIED** | Setup secret display + live 6-digit code confirmation (`POST /auth/mfa/setup` & `/mfa/enable`). |
| Personal Data Export (JSON) | **VERIFIED** | Downloads strictly scoped JSON archive from `GET /api/v1/workspace/export` with zero credential leakage. |
| Self-Service Account Deletion | **VERIFIED** | Requires typing `DELETE` + password confirmation; blocks deletion of last active admin; revokes all sessions. |
| Existing News Pages (Dashboard, Articles, Stories, Sources, Comparisons, Reports) | **VERIFIED** | All 24 existing Vitest suites (416 tests) + 6 new `AuthAndPortals` tests = **422/422 passing**. |
