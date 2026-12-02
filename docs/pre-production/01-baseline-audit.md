# 01 — Baseline Pre-Production Audit Report

**Project:** Parallax — News Bias and Framing Analysis System  
**Audit Date:** 2026-12-02  
**Branch:** `main` (HEAD `21ac8e6`)  
**Working Tree at Audit Start:** Clean (`nothing to commit, working tree clean`)  
**PostgreSQL Live State:** PostgreSQL 18.6 (`news_bias_db`), 36 tables, Alembic head `0003_auth_user_admin_tables`  
**Qdrant Live State:** Persistent local storage (`./qdrant_data`), collection `article_embeddings`, 53 points, 384-dim Cosine  

---

## 1. Baseline Verification Commands & Results

| Check | Command | Exit Code | Actual Result |
| --- | --- | --- | --- |
| Git status | `git status && git branch -a` | `0` | Clean working tree on `main` (`21ac8e6`), synced with `origin/main` |
| Backend tests | `PYTHONPATH=. .venv/bin/pytest tests/ -q` | `0` | `268 passed, 2 skipped, 1 warning in 8.29s` |
| Frontend tests | `cd frontend && npm test -- --run` | `0` | `24 passed test files, 416 passed tests` |
| Frontend build | `cd frontend && npm run build` | `0` | Vite production bundle succeeded |
| Frontend lint | `cd frontend && npm run lint` | `0` | `0 errors, 13 warnings` (`AuthContext.jsx`, `UserWorkspace.jsx`, etc.) |
| PostgreSQL check | `PYTHONPATH=. .venv/bin/python scripts/verify_postgres.py` | `0` | Connected to `news_bias_db`, FK traversal passed, cleanup succeeded |
| Qdrant check | `VectorDatabaseService` collection inspection | `0` | `article_embeddings` active with 53 vectors (size=384, Cosine) |

---

## 2. Live Database Snapshot (Baseline — Preserved Untouched)

| Table | Baseline Row Count |
| --- | --- |
| `users` | 3 |
| `articles` | 224 |
| `news_sources` | 67 |
| `stories` | 9 |
| `events` | 20 |
| `article_embeddings` | 38 |
| `news_comparisons` | 11 |
| `reports` | 3 |
| `user_bookmarks` | 0 |
| `user_collections` | 0 |
| `admin_audit_logs` | 0 |
| `ingestion_job_runs` | 0 |
| `ai_usage_logs` | 0 |

---

## 3. Feature-by-Feature Baseline Classification

Status legend: `VERIFIED`, `IMPLEMENTED BUT NOT VERIFIED`, `PARTIALLY IMPLEMENTED`, `FAILED`, `NOT IMPLEMENTED`, `BLOCKED`.

| Area / Feature | Baseline Status | Evidence & Notes |
| --- | --- | --- |
| RSS news collection (`rss_ingestion.py`) | **VERIFIED** | Covered by `tests/test_rss_ingestion.py`; live DB holds 224 articles from 67 sources. Missing SSRF protection & response-size cap. |
| News API / Manual article ingestion (`POST /articles`) | **VERIFIED** | Covered by `tests/test_api_endpoints.py`; unauthenticated write route needs RBAC enforcement. |
| Article preprocessing & duplicate detection | **VERIFIED** | Covered by `tests/test_text_preprocessing.py`, `tests/test_comparison_and_reports.py`. |
| Semantic embeddings (`sentence-transformers`, 384d) | **VERIFIED** | Covered by `tests/test_semantic_embeddings.py` & `tests/test_article_embeddings.py`. |
| Persistent Qdrant vector search | **VERIFIED** | Persistent `./qdrant_data` active with 53 vectors (384d Cosine); covered by `tests/test_vector_db_and_similarity.py`. |
| SAME / RELATED / DIFFERENT article matching | **VERIFIED** | Covered by `tests/test_article_matching.py`. |
| Story & event grouping + timelines | **VERIFIED** | Covered by `tests/test_story_event_grouping.py` & `tests/test_parallax_improvements.py`. |
| Content extraction (topics, entities, aliases, facts, quotes) | **VERIFIED** | Covered by `tests/test_content_extraction.py` & `tests/test_entities.py`. |
| Tone & framing analysis | **VERIFIED** | Covered by `tests/test_tone_and_framing.py`. |
| Political presentation signals | **VERIFIED** | Covered by `tests/test_political_signal.py`. |
| AI-generated-text likelihood estimation | **VERIFIED** | Covered by `tests/test_ai_detection.py`. |
| Publisher comparisons & evidence-based reports | **VERIFIED** | Covered by `tests/test_comparison_and_reports.py`. |
| Existing dashboards & frontend news pages | **VERIFIED** | Covered by 24 Vitest files (416 passing tests). |
| Email/password auth & Argon2id hashing | **PARTIALLY IMPLEMENTED** | Registration, login, refresh rotation, logout work, but refresh tokens sit in `localStorage`, no HttpOnly cookie/CSRF, no replay detection revoking all sessions, no auth rate limiting, `dev_reset_token` leaked in response. |
| Email verification & password reset delivery | **BLOCKED** | Models/tokens exist, but no email provider (SMTP/Resend/SES) is configured and `/verify-email` endpoint is missing. |
| Administrator MFA (TOTP) | **NOT IMPLEMENTED** | `mfa_enabled` and `mfa_secret` columns exist on `users`, but zero TOTP setup/verify/enforcement logic exists. |
| Google Authentication | **FAILED** | **P0 Security Defect:** `POST /api/v1/auth/google` accepts unverified raw email/profile payloads and decodes JWT with `verify_signature=False`. `GoogleSignInButton.jsx` contains a fake `about:blank` account picker popup. |
| Role-Based Access Control (RBAC) | **PARTIALLY IMPLEMENTED** | `/api/v1/admin/*` enforces `require_admin`, but `POST /sources`, `POST /ingestion/run`, `POST /ingestion/scheduler/trigger` lack admin auth. No last-admin protection when demoting/suspending another admin; suspending user does not revoke active sessions. |
| Multi-user data isolation | **IMPLEMENTED BUT NOT VERIFIED** | Workspace queries filter by `user_id == current_user.id`, but zero cross-user IDOR tests exist and personal data export / account deletion endpoints are missing. |
| User Portal (`UserWorkspace.jsx`) | **PARTIALLY IMPLEMENTED** | Bookmarks, collections, and feedback exist; missing private notes UI, collection deletion/detail, profile/preferences UI, data export, account deletion, and visible error handling. |
| Admin Portal (`AdminPortal.jsx`) | **PARTIALLY IMPLEMENTED** | Overview, users, audit logs, and feedback triage exist; contains hardcoded operational text ("Connected on port 5432. All 36 relational tables..."), missing user search, role toggle, session revocation, manual ingestion + job history, system settings UI, AI usage monitoring, and MFA controls. |
| Database migrations (`alembic/`) | **PARTIALLY IMPLEMENTED** | Live DB has `auth_provider`, `provider_user_id`, `avatar_url` on `users`, but `0003_auth_user_admin_tables.py` omits them — fresh migration would diverge from ORM `User` model! |
| RSS background scheduler | **PARTIALLY IMPLEMENTED** | Async lock prevents in-process overlaps, but does not persist `IngestionJobRun` records, has no distributed/DB lock for multi-worker deployments, and exposes unauthenticated trigger. |
| Application security headers & CORS | **FAILED** | `allow_origins=["*"]` with `allow_credentials=True` in `app/main.py`; no CSP/HSTS/X-Content-Type-Options/Frame-Options/Referrer-Policy headers; `/docs` exposed unconditionally. |
| SSRF protection on RSS feeds | **NOT IMPLEMENTED** | `rss_ingestion.py` fetches arbitrary URLs without private-IP/metadata blocking or response-size limits. |
| Secrets & environment hygiene | **FAILED** | Literal personal DB password exists in `tests/test_parallax_improvements.py:374` and Git history (`889fb03`, `7ee7e5c`); `scripts/verify_postgres.py:39` prints raw `DATABASE_URL`; `requirements.txt` missing `argon2-cffi`, `PyJWT`, `email-validator`. |
| API rate limiting & AI cost protection | **NOT IMPLEMENTED** | No rate limiter (`429`), no per-user/global AI quotas, no `ai_usage_logs` recording. |
| Public SEO, robots.txt, sitemap, legal drafts | **NOT IMPLEMENTED** | Missing `robots.txt`, `sitemap.xml`, Open Graph tags, custom 404 handling, and legal/privacy/attribution draft docs. |
| Production monitoring & observability | **PARTIALLY IMPLEMENTED** | Only basic `GET /health`; missing structured logging, `X-Request-ID`, `/health/live`, `/health/ready`, restricted admin diagnostics, and request metrics. |
| Docker / Production deployment & CI/CD | **NOT IMPLEMENTED** | Only dev `docker-compose.yml` (Postgres only). No backend/frontend `Dockerfile`, `.dockerignore`, reverse proxy config, or `.github/workflows/`. |
| Browser E2E & Load testing | **NOT IMPLEMENTED** | Playwright and Locust/k6 are not installed; no automated load/concurrency suite yet. |

---

## 4. Priority Defect Register (Baseline)

| ID | Severity | Area | Summary |
| --- | --- | --- | --- |
| DEF-01 | **P0** | Google Auth | `POST /api/v1/auth/google` accepts unverified email/profile JSON and decodes JWTs with `verify_signature=False`, enabling instant account takeover of any email (including admins). |
| DEF-02 | **P0** | Frontend Google Auth | `GoogleSignInButton.jsx` includes a simulated `about:blank` account picker that authenticates arbitrary email addresses. |
| DEF-03 | **P0** | RBAC | `POST /api/v1/ingestion/run`, `POST /api/v1/ingestion/scheduler/trigger`, and `POST /api/v1/sources` allow unauthenticated / non-admin execution in production. |
| DEF-04 | **P0** | SSRF | `rss_ingestion.py` fetches arbitrary user-supplied RSS URLs without blocking loopback, RFC1918 private IPs, link-local cloud metadata (`169.254.169.254`), or unsafe redirects. |
| DEF-05 | **P0** | Secrets | Literal personal DB password string is tracked in `tests/test_parallax_improvements.py:374` and Git history (`889fb03`, `7ee7e5c`); `scripts/verify_postgres.py:39` prints raw `DATABASE_URL` to stdout. |
| DEF-06 | **P0** | CORS / Cookies | `app/main.py` configures `allow_origins=["*"]` with `allow_credentials=True`; refresh tokens are persisted in `localStorage`. |
| DEF-07 | **P1** | Auth / Sessions | No refresh-token replay detection (revoking all sessions on reused revoked token); suspending a user does not revoke active sessions; `forgot-password` returns `dev_reset_token` unconditionally. |
| DEF-08 | **P1** | Auth / Admin MFA | Administrator TOTP MFA is unimplemented despite schema columns. |
| DEF-09 | **P1** | RBAC | Admin demotion/suspension lacks last-active-admin protection across all admins. |
| DEF-10 | **P1** | Migrations | `0003_auth_user_admin_tables.py` omits `auth_provider`, `provider_user_id`, `avatar_url` present on `User` model — fresh Alembic migration fails schema parity. |
| DEF-11 | **P1** | Dependencies | `requirements.txt` omits `argon2-cffi`, `PyJWT`, and `email-validator`, breaking clean production installs/containers. |
| DEF-12 | **P1** | Rate Limiting / Cost | No rate limiting (`429`) on auth/AI endpoints and no per-user/global AI usage quotas. |
| DEF-13 | **P1** | Production Startup | App allows starting with `ENVIRONMENT=production` using default `JWT_SECRET_KEY`, `DEBUG=True`, `EMBEDDING_PROVIDER=mock`, or `QDRANT_URL=:memory:`. |
| DEF-14 | **P2** | Admin Portal | Hardcoded operational telemetry strings in `AdminPortal.jsx`; missing search, role management, session revocation, ingestion jobs, settings UI, AI usage view, and MFA setup. |
| DEF-15 | **P2** | User Portal | Missing profile/preferences UI, private notes view, collection delete/detail, personal data export, account deletion, and visible error banners; 13 oxlint warnings. |
| DEF-16 | **P2** | Scheduler | RSS scheduler does not persist `IngestionJobRun` history records or acquire a DB/distributed lock across multiple instances. |
| DEF-17 | **P2** | Observability / Deploy | Missing liveness/readiness probes, request IDs, structured logs, Dockerfiles, `.dockerignore`, reverse proxy config, CI/CD workflows, SEO metadata, and legal drafts. |
