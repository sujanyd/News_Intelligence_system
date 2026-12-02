# 17 — Final Pre-Production Readiness Report

**Project:** Parallax — News Bias and Framing Analysis System  
**Audit Completed:** 2026-12-02  
**Branch:** `main`  
**Release Classification:** **`READY FOR STAGING ONLY`**

---

## 1. Repository & Change Summary
- **Branch:** `main` (existing Git history preserved; no commits pushed without owner authorization).
- **Existing Functionality Preserved:** 100% of original news intelligence pipelines (RSS ingestion, preprocessing, deduplication, 384d semantic embeddings, persistent Qdrant vector search, SAME/RELATED/DIFFERENT matching, story/event grouping & timelines, entity/alias/topic/fact/quote extraction, tone & framing, political presentation signals, AI-likelihood estimation, publisher comparisons, evidence reports, dashboards, user portal, admin portal).
- **Key Files Created:**
  - Security & Operations: `app/core/ssrf.py`, `app/core/rate_limit.py`, `app/core/security_headers.py`
  - Migration: `alembic/versions/0004_oauth_columns_and_indexes.py`
  - Tests & Benchmarking: `tests/test_preproduction_security_and_isolation.py`, `frontend/src/tests/AuthAndPortals.test.jsx`, `scripts/load_test.py`
  - Production Deployment & CI: `Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `.dockerignore`, `docker-compose.prod.yml`, `.github/workflows/ci.yml`, `frontend/.env.example`, `frontend/public/robots.txt`, `frontend/public/sitemap.xml`
  - Documentation & Legal Drafts: `docs/pre-production/01` through `17`, `docs/legal/DRAFT_PRIVACY_TERMS_AND_PUBLISHER_RIGHTS.md`

---

## 2. Functionality Status Summary

| Subsystem | Status | Notes |
| --- | --- | --- |
| User Portal | **VERIFIED** | Bookmarks (P1 bug fixed), collections, private notes, feedback, profile/preferences, TOTP MFA enrollment, JSON data export, self-service account deletion. |
| Admin Portal | **VERIFIED** | Live DB/Qdrant/scheduler telemetry (zero hardcoded text), user search, suspend/activate, role toggle with last-admin guard, session revocation, manual RSS run + persistent `IngestionJobRun` table, settings, AI usage/quotas, audit ledger, feedback triage. |
| Email/Password Authentication & MFA | **VERIFIED** | Argon2id, HttpOnly refresh cookie + CSRF double-submit, refresh replay detection, `sid` session revocation, login lockout, RFC 6238 TOTP MFA. |
| Transactional Email Delivery | **BLOCKED** | No SMTP provider configured yet (`SMTP_HOST` empty). Endpoint honestly reports `503` / `blocked_unconfigured`. |
| Google OAuth Preparation | **VERIFIED (DISABLED BY DESIGN)** | Fake popup removed; arbitrary payloads rejected (`422`); returns `503` until `GOOGLE_CLIENT_ID` configured; cryptographic RS256 JWKS verification, no auto-takeover, no MFA bypass ready for post-deployment activation. |
| Existing News Intelligence Pipeline | **VERIFIED** | 100% regression pass across all pipeline stages; SSRF & 5 MB size cap added. |
| RSS Background Scheduler | **VERIFIED** | Async lock + PostgreSQL `pg_try_advisory_lock` distributed lock + persistent `IngestionJobRun` history. |
| Embedding & Vector Providers | **VERIFIED** | Local `sentence-transformers/all-MiniLM-L6-v2` (384d) + persistent Qdrant (`./qdrant_data`, 53 vectors); production guard forbids `mock` embeddings & `:memory:` Qdrant. |

---

## 3. Database & Backup Verification
- **PostgreSQL:** Connected to live PostgreSQL 18.6 (`news_bias_db`), **36 tables**, Alembic head `0004_oauth_columns_and_indexes`.
- **Data Preservation:** All original records preserved untouched (`articles=224`, `news_sources=67`, `stories=9`, `events=20`, `article_embeddings=38`, `news_comparisons=11`, `reports=3`, `users=3`).
- **Fresh Migration & Rollback:** Verified `0001 -> 0004`, `0004 -> 0003`, and `0003 -> 0004` on disposable PostgreSQL DB (`0.56 s`, 36 tables).
- **Backup & Restore:** Verified `pg_dump` (`257.8 KB`, `0.99 s`) + full restore into disposable DB (`0.16 s`) with **100% table & row parity**.
- **Qdrant Persistence & Snapshot Restore:** Verified snapshot copy (`0.002 s`), fresh client mount (`53` points, `384d` Cosine), and cosine vector search (`1.0000` top score).

---

## 4. Automated Testing Evidence

| Suite | Command | Exit Code | Discovered | Executed | Passed | Failed | Skipped |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Backend (unit, integration, auth, RBAC, isolation, SSRF, security, pipeline) | `PYTHONPATH=. .venv/bin/pytest tests/ -q` | `0` | 295 | 295 | **293** | **0** | 2 *(offline live-network skips)* |
| Frontend (Vitest component & portal security) | `cd frontend && npm test -- --run` | `0` | 422 | 422 | **422** | **0** | 0 |
| Frontend Lint | `cd frontend && npm run lint` | `0` | 116 files | 116 files | **0 errors** | **0** | 4 non-blocking warnings |
| Frontend Production Build | `cd frontend && npm run build` | `0` | 106 modules | 106 modules | **PASS** | **0** | 0 |
| Browser E2E (Playwright against live staging) | N/A (`playwright` not installed; no staging URL yet) | N/A | 7 journeys | 0 | 0 | 0 | **NOT RUN (BLOCKED)** |

---

## 5. Performance & Capacity (Single Local Uvicorn Worker)
- **10 concurrent users (50 reqs):** `437.4 RPS`, `p50=13.0 ms`, `p95=60.0 ms`, `p99=63.0 ms`, `0.00%` error rate.
- **50 concurrent users (200 reqs):** `334.1 RPS`, `p50=110.2 ms`, `p95=246.1 ms`, `p99=288.8 ms`, `0.00%` error rate.
- **100 concurrent users (300 reqs, after DEF-19 QueuePool fix):** `161.6 RPS`, `p50=245.7 ms`, `p95=1258.1 ms`, `p99=1503.8 ms`, `0.00%` error rate.
- **500 & 1,000 concurrent users:** **NOT RUN** (requires multi-worker staging deployment + PgBouncer + external Qdrant container).

---

## 6. Security Summary
- **Discovered & Resolved:** 19 defects across P0/P1/P2 (Google OAuth bypass, fake picker, unauthenticated write routes, SSRF, exposed test password literal, unmasked DB URL log, wildcard credentialed CORS, localStorage refresh tokens, missing replay detection/MFA/last-admin guard/rate limits/AI quotas, `Article.publisher` 500 crash, `QueuePool` burst deadlock).
- **Remaining Security / Operational Blockers Requiring Owner Action:**
  1. **Rotate local PostgreSQL password** (historically present in Git commits `889fb03` and `7ee7e5c`; never reuse in staging/production).
  2. **Configure SMTP email delivery** (`SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`) and test live email verification & password reset.
  3. **Deploy to HTTPS staging** (`docker-compose.prod.yml` or cloud provider), run Playwright browser E2E journeys A–G against staging, and verify live TLS/HSTS/HttpOnly cookies.
  4. **Connect external error & uptime monitoring alerts** (Sentry / UptimeRobot / Prometheus) and test alert delivery.
  5. **Review & approve draft legal policies** (`docs/legal/DRAFT_PRIVACY_TERMS_AND_PUBLISHER_RIGHTS.md`) with owner contact/takedown details.

---

## 7. Release Decision

> **DECISION: `READY FOR STAGING ONLY`**

The codebase, security architecture, RBAC, multi-user data isolation, PostgreSQL/Qdrant persistence, backup/restore procedures, production container configs, and automated backend/frontend test suites (`715` executed automated tests, `0` failures) are hardened and verified. The application is **not** classified `READY FOR CONTROLLED PRODUCTION LAUNCH` solely because the 5 external/staging gates listed in Section 6 (password rotation, SMTP email delivery, HTTPS staging verification + Playwright E2E, live alerting, and owner legal sign-off) require real staging infrastructure and owner credentials. Google OAuth remains securely disabled and is **not** a launch blocker.
