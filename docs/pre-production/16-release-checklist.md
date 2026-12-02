# 16 — Pre-Production Release Checklist

## Completed & Verified in Codebase
- [x] Phase 0 baseline audit completed (`01-baseline-audit.md`)
- [x] Argon2id hashing, HttpOnly refresh cookie + CSRF, replay detection, immediate `sid` session revocation verified
- [x] Administrator & User TOTP MFA implemented and verified end-to-end
- [x] Fake Google picker removed; Google OAuth securely disabled (`503`) until `GOOGLE_CLIENT_ID` is configured
- [x] Complete RBAC enforcement across admin & operational write routes (`strict_client` verified)
- [x] Multi-user data isolation verified across User A, User B, and Admin (0 leaks; `Article.publisher` P1 bug fixed)
- [x] SSRF protection & 5 MB feed size cap verified against 10 internal/metadata vectors
- [x] Security headers, explicit CORS origins, rate limiting (`429`), AI daily quotas, and production startup fail-fast validation verified
- [x] Live PostgreSQL (`36` tables, `224` articles preserved), Alembic `0004` migration + fresh upgrade/rollback verified
- [x] PostgreSQL `pg_dump` backup + disposable DB restore parity (`100%`) verified
- [x] Persistent Qdrant (`53` vectors, `384d` Cosine) snapshot copy + restore + search verified
- [x] Backend suite (`293 passed, 0 failed`), Frontend suite (`422 passed, 0 failed`), Frontend lint (`0 errors`), Production Vite build (`PASS`)
- [x] Production `Dockerfile`, `frontend/Dockerfile`, `frontend/nginx.conf`, `.dockerignore`, `docker-compose.prod.yml`, `.github/workflows/ci.yml` created
- [x] `robots.txt`, `sitemap.xml`, Open Graph tags, `noindex` on private routes, and draft legal/privacy/attribution policies created

## Mandatory Manual Items Remaining Before Controlled Public Launch
- [ ] **BLOCKER 1 (Credential Rotation):** Rotate local PostgreSQL password (historically present in Git commits `889fb03`, `7ee7e5c`) and generate fresh production secrets (`JWT_SECRET_KEY`, `POSTGRES_PASSWORD`, `QDRANT_API_KEY`).
- [ ] **BLOCKER 2 (Email Delivery):** Configure a real SMTP/transactional email provider (`SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`) and test live delivery of verification & password-reset emails.
- [ ] **BLOCKER 3 (Staging Deployment & Browser E2E):** Deploy `docker-compose.prod.yml` to an HTTPS staging environment, verify live TLS/HSTS/cookies, and run automated Playwright browser E2E journeys (A–G) against staging.
- [ ] **BLOCKER 4 (Monitoring & Alert Delivery):** Connect external error tracking & uptime alerting (e.g. Sentry + UptimeRobot/Prometheus) and verify live alert delivery.
- [ ] **BLOCKER 5 (Legal Owner Review):** Owner review and sign-off of `docs/legal/DRAFT_PRIVACY_TERMS_AND_PUBLISHER_RIGHTS.md` (including India DPDP Act applicability & publisher contact email).
- [ ] **OPTIONAL (Post-Deployment):** Configure `GOOGLE_CLIENT_ID` & `VITE_GOOGLE_CLIENT_ID` per `13-google-oauth-activation.md` after obtaining your production HTTPS domain.
