# 11 — Provider-Independent Production Deployment Guide

## 1. Architecture Overview
Parallax deploys cleanly across any container or cloud host (Render, Railway, Fly.io, AWS ECS/EC2, GCP Cloud Run/Compute Engine, DigitalOcean, or self-hosted Docker):
- **Frontend:** Static React/Vite SPA served via Nginx (`frontend/Dockerfile` + `frontend/nginx.conf`) or static CDN (Cloudflare Pages / Netlify / Vercel).
- **Backend API:** FastAPI (`Dockerfile`, port `8000`, non-root user, `/health/live` & `/health/ready`).
- **Database:** Single managed PostgreSQL 16+ instance (private network only — never publicly exposed without IP allowlist/SSL).
- **Vector Store:** Dedicated persistent Qdrant container (`docker-compose.prod.yml`) or Qdrant Cloud with `QDRANT_API_KEY`.

## 2. Pre-Deployment Checklist (Required Before Going Live)
1. Provision managed **PostgreSQL 16+** (with separate migration & least-privilege runtime DB users if desired) and persistent **Qdrant** (with `QDRANT_API_KEY`).
2. Configure all required environment variables (see `docs/pre-production/12-environment-variables.md`).
   - Verify `ENVIRONMENT=production`, `DEBUG=False`, strong `JWT_SECRET_KEY` (>= 32 random chars), explicit `CORS_ORIGINS`, `COOKIE_SECURE=True`, and non-mock `EMBEDDING_PROVIDER`.
3. Configure an **SMTP / transactional email provider** (`SMTP_HOST`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL`) for email verification and password reset delivery.
4. Put **HTTPS / TLS** termination (Caddy, Nginx + Let's Encrypt, Cloudflare, or cloud load balancer) in front of the frontend and API domains.

## 3. Deployment Steps (Docker Compose Reference)
```bash
# 1. Run non-destructive database migrations (NEVER reset production data)
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head

# 2. Launch the full stack
docker compose -f docker-compose.prod.yml up -d --build

# 3. Bootstrap the first Administrator interactively (no hardcoded passwords)
docker compose -f docker-compose.prod.yml exec backend python scripts/bootstrap_admin.py

# 4. Sign in as the Administrator and enable TOTP MFA immediately via Workspace -> Profile & Privacy
```

## 4. Multi-Replica Scaling Note
- Keep `RSS_SCHEDULER_ENABLED=True` on **one** designated worker (and PostgreSQL advisory lock `_PG_SCHEDULER_ADVISORY_LOCK_KEY` provides an additional DB-level safety net against duplicate scheduled runs).
- Point all backend replicas to the shared **Qdrant HTTP server** (`QDRANT_URL=http://qdrant:6333`, `QDRANT_PATH=""`) rather than local disk.
- If running multiple backend replicas behind a load balancer, upgrade the in-process rate limiter (`app/core/rate_limit.py`) to a shared Redis backend.
