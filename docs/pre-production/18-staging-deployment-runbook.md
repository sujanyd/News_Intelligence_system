# 18 — Staging Deployment Runbook & Cost/Architecture Guide

## 1. Actual Measured Resource Profile
Measured directly on the Parallax codebase (2026-12-02):
- **FastAPI + PyTorch + `sentence-transformers/all-MiniLM-L6-v2`:** `553.5 MB` peak RSS on cold start (`3.31 s` load time); `700–900 MB` under 50–100 concurrent requests.
- **Python Environment Footprint:** `1.2 GB` (dominated by `torch` + model weights).
- **Frontend Production Bundle:** `584 KB` total (`130.2 KB` gzipped JS + `14.8 KB` gzipped CSS).
- **PostgreSQL + Qdrant Initial Disk:** `< 50 MB` initially; plan `10–20 GB` SSD headroom for 100k+ articles, backups, and vector indexes.
- **Why Free 512 MB PaaS Tiers Fail:** Render Free (`512 MB`, spins down after 15 min idle, no persistent disk for Qdrant, kills background RSS scheduler) and Fly.io `256 MB` will **OOM** with local `sentence-transformers` and lose scheduled RSS collection.

---

## 2. Recommended Budget-Friendly Hosting Architectures

### Option A (Recommended Best Value — Full Local Embeddings + Persistent Storage + Continuous RSS Scheduler): Single 4 GB RAM Linux VPS + Docker Compose + Caddy
| Component | Provider Example | Specs | Estimated Monthly Cost |
| --- | --- | --- | --- |
| Compute + Docker (Frontend Nginx, FastAPI, PostgreSQL 16, Qdrant, Caddy TLS) | **Hetzner Cloud CX22** *(or DigitalOcean 4 GB Droplet / Oracle Cloud Always Free ARM 24 GB)* | 2 vCPU, **4 GB RAM**, 40 GB NVMe SSD | **$4.50–$6.00/mo** *(Hetzner)* · **$0/mo** *(Oracle Free ARM)* · **$24/mo** *(DigitalOcean)* |
| Domain + DNS + DDoS Protection | Namecheap / Cloudflare Registrar + Cloudflare Free DNS | Custom domain + SSL | **~$1/mo** ($10–$12/yr) |
| Transactional Email (SMTP) | **Brevo Free** (300 emails/day) or **Resend Free** (100/day, 3,000/mo) | STARTTLS port `587` | **$0/mo** |
| Uptime & Error Monitoring | **UptimeRobot Free** (50 monitors, 5-min) + **Sentry Developer Free** (5k errors/mo) | Email/Slack/Telegram alerts | **$0/mo** |
| Automated Off-Site Backups | Backblaze B2 (10 GB free) or Cloudflare R2 (10 GB free) | Encrypted daily `pg_dump` + Qdrant snapshots | **$0/mo** |
| **Total Estimated Monthly Cost** | | | **~$5.50–$7.00/month** *(Hetzner)* |

### Option B (Managed PaaS Alternative — Zero Server Maintenance)
- Switch `EMBEDDING_PROVIDER="gemini"` (or `openai`) to remove `torch` (~550 MB RAM), deploy Frontend on **Cloudflare Pages ($0)**, Backend on **Render Starter ($7/mo, always-on)**, Database on **Neon / Supabase PostgreSQL Free–$19/mo**, and Vector DB on **Qdrant Cloud Free Tier (1 GB RAM)**. Total: **~$7–$26/mo** + minimal embedding API usage.

---

## 3. Credential Rotation & Secret Generation (Task 1)

### A. Historical Secret Exposure Audit
- **Tracked Files in `HEAD`:** Clean (zero active personal DB passwords, JWT secrets, or API keys in tracked files).
- **Historical Git Commits:** Commits `889fb03` and `7ee7e5c` historically contained the local macOS PostgreSQL password. Shared Git history is preserved untouched per policy; therefore **rotate your local PostgreSQL password immediately** and never reuse it in staging or production.

### B. Exact Local PostgreSQL Password Rotation Commands
```bash
# 1. Generate a fresh 32-character local DB password (copy the output)
PYTHONPATH=. .venv/bin/python scripts/generate_secrets.py --env staging

# 2. Rotate the PostgreSQL password on your local PostgreSQL 18 instance
/Library/PostgreSQL/18/bin/psql -h localhost -p 5432 -U postgres -d news_bias_db \
  -c "ALTER USER postgres WITH PASSWORD '<NEW_GENERATED_PASSWORD>';"

# 3. Update DATABASE_URL in your gitignored local `.env` with the new password
# 4. Verify live app connectivity (password is automatically masked in output)
PYTHONPATH=. .venv/bin/python scripts/verify_postgres.py
```

### C. Generate Independent Staging & Production Secrets
```bash
# Generate fresh staging secrets (JWT_SECRET_KEY, QDRANT_API_KEY, POSTGRES_PASSWORD)
PYTHONPATH=. .venv/bin/python scripts/generate_secrets.py --env staging > .env.staging.secrets

# Generate fresh, completely separate production secrets
PYTHONPATH=. .venv/bin/python scripts/generate_secrets.py --env production > .env.production.secrets
```
*(Both `.env.*` files are excluded by `.gitignore` — never force-add them to Git.)*

---

## 4. Transactional Email Setup (Task 2 — SMTP)

Parallax implements real stdlib STARTTLS SMTP delivery in `app/services/email_service.py` (never simulates delivery).

### Recommended Free Providers
1. **Brevo (Recommended Free Tier):** 300 transactional emails/day, standard SMTP relay (`smtp-relay.brevo.com`, port `587`).
2. **Resend:** 100 emails/day (3,000/month), SMTP relay (`smtp.resend.com`, port `587`, user `resend`, password = API key).

### Required SMTP Environment Variables
```bash
SMTP_HOST="smtp-relay.brevo.com"
SMTP_PORT=587
SMTP_USER="<your_smtp_login>"
SMTP_PASSWORD="<your_smtp_api_key_or_password>"
SMTP_FROM_EMAIL="no-reply@parallax.yourdomain.com"
SMTP_USE_TLS=True
```
Manual steps required in your provider dashboard: verify your sender domain DNS records (`SPF`, `DKIM`, `DMARC`) so verification and password-reset emails do not land in spam.

---

## 5. Investigation of Previously Skipped Backend Tests & Frontend Lint Warnings (Task 5)

| Item | Root Cause | Blocker? |
| --- | --- | --- |
| `tests/test_database.py::test_postgresql_live_connection_and_core_models` | Skipped ONLY when pytest ran inside the network-isolated sandbox (TCP `127.0.0.1:5432` blocked). **PASSED** when executed with live PostgreSQL access (`17/17 passed in 0.53s`). | **NO** (passes live) |
| `tests/test_migrations.py::test_alembic_upgrade_head_on_empty_postgresql_database` | Same sandbox TCP restriction. **PASSED** against live PostgreSQL 18.6 (`0001 -> 0004`, verified all 36 tables). | **NO** (passes live) |
| 4 Frontend `oxlint` warnings (`AuthContext.jsx`, `GoogleSignInButton.jsx`, `AdminPortal.jsx`, `UserWorkspace.jsx`) | React 19 Compiler advisory warnings (`only-export-components` for `useAuth` hook next to `AuthProvider`, and `set-state-in-effect` for async data-fetch loaders called on tab switch). `0` errors; all 422 unit tests & Playwright E2E pass. | **NO** (non-blocking style advisories) |

---

## 6. Exact Staging Deployment Steps (In Order)

```bash
# 1. On your staging Linux VPS (with Docker Engine + Docker Compose + Caddy installed):
git clone https://github.com/sujanyd/News_Intelligence_system.git /opt/parallax
cd /opt/parallax

# 2. Create gitignored staging environment file (populate fresh generated secrets & SMTP vars)
cp .env.example .env
# Edit .env: set ENVIRONMENT=production, DEBUG=False, HTTP_PORT=8080,
# FRONTEND_URL=https://staging.parallax.yourdomain.com,
# CORS_ORIGINS=https://staging.parallax.yourdomain.com,
# fresh POSTGRES_PASSWORD, JWT_SECRET_KEY, QDRANT_API_KEY, and SMTP_* vars.

# 3. Configure Caddy automatic HTTPS reverse proxy
sudo cp deploy/Caddyfile.example /etc/caddy/Caddyfile
# Replace staging.parallax.yourdomain.com with your real staging domain
sudo systemctl reload caddy

# 4. Build images & start PostgreSQL + Qdrant first
docker compose -f docker-compose.prod.yml up -d postgres qdrant

# 5. Run non-destructive Alembic database migrations (NEVER reset data)
docker compose -f docker-compose.prod.yml run --rm backend alembic upgrade head

# 6. Start Backend + Frontend containers
docker compose -f docker-compose.prod.yml up -d --build backend frontend

# 7. Bootstrap the first Administrator interactively (no hardcoded passwords)
docker compose -f docker-compose.prod.yml exec backend python scripts/bootstrap_admin.py
```

---

## 7. Staging Verification Commands

```bash
# 1. Automated HTTP, TLS, Security Header, RBAC & Disabled-Google Smoke Check
PYTHONPATH=. .venv/bin/python scripts/staging_smoke_check.py \
  --base-url https://staging.parallax.yourdomain.com

# 2. Full Playwright Browser End-to-End Suite Against Staging URL
cd frontend
E2E_BASE_URL=https://staging.parallax.yourdomain.com \
E2E_API_URL=https://staging.parallax.yourdomain.com \
npm run test:e2e
```

---

## 8. Rollback Instructions

```bash
# 1. Code rollback to previous known-good commit
git checkout <previous-verified-sha>
docker compose -f docker-compose.prod.yml up -d --build backend frontend

# 2. Database migration rollback (if needed — e.g. 0004 -> 0003)
docker compose -f docker-compose.prod.yml run --rm backend alembic downgrade -1

# 3. Full PostgreSQL point-in-time / dump restore (catastrophic recovery)
pg_restore --clean --if-exists --no-owner --dbname="$DATABASE_URL" /backups/parallax_latest.dump

# 4. Qdrant vector reconstruction from PostgreSQL (if vector volume lost)
docker compose -f docker-compose.prod.yml exec backend python scripts/reindex_embeddings.py
```
