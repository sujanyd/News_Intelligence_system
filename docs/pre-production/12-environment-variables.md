# 12 — Environment Variables Reference

## 1. Backend Environment Variables (`.env` / Secret Manager)

| Variable | Required in Prod? | Safe Default (Dev) | Production Requirement |
| --- | --- | --- | --- |
| `ENVIRONMENT` | **Yes** | `development` | Must be `production` (activates strict startup validation, HSTS, Secure cookies, disables `/docs`). |
| `DEBUG` | **Yes** | `True` | Must be `False` (startup fails if `True` in production). |
| `DATABASE_URL` | **Yes** | local Postgres | Managed PostgreSQL `postgresql+psycopg://...` with rotated strong password & SSL (`?sslmode=require`). |
| `JWT_SECRET_KEY` | **Yes** | dev string | High-entropy secret (`>= 32` random bytes, e.g. `openssl rand -hex 32`). Startup refuses dev default. |
| `FRONTEND_URL` | **Yes** | `http://localhost:5173` | Exact HTTPS production origin (e.g. `https://parallax.yourdomain.com`). |
| `CORS_ORIGINS` | **Yes** | localhost origins | Comma-separated exact HTTPS origins. `*` is rejected in production. |
| `COOKIE_SECURE` | Auto-True in Prod | `False` | Forced `True` automatically when `ENVIRONMENT=production`. |
| `QDRANT_URL` | **Yes** | `""` (uses `QDRANT_PATH`) | Persistent Qdrant server URL (e.g. `http://qdrant:6333` or Qdrant Cloud). `:memory:` rejected in prod. |
| `QDRANT_API_KEY` | Recommended | `""` | Strong API key protecting Qdrant instance. |
| `EMBEDDING_PROVIDER` | **Yes** | `sentence-transformers` | `sentence-transformers`, `openai`, or `gemini`. `mock` rejected in production. |
| `EMBEDDING_API_KEY` | Only if OpenAI/Gemini | `""` | Never expose in frontend `VITE_*` variables. |
| `GOOGLE_CLIENT_ID` | Optional (Deferred) | `""` | Leave blank until production domain is live; Google Auth stays safely disabled (`503`). |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM_EMAIL` | Required for Email Verification & Password Reset | `""` | Configure real SMTP relay (Resend, Postmark, AWS SES, Brevo) before launching public self-signup. |
| `RATE_LIMIT_ENABLED` | Recommended | `True` | Keep `True` in production. |
| `AI_DAILY_USER_QUOTA` / `AI_DAILY_GLOBAL_QUOTA` | Recommended | `150` / `3000` | Adjust according to server capacity and API budget. |
| `RSS_SCHEDULER_ENABLED` | Optional | `True` | `True` on one scheduler instance; `False` on extra API replicas. |

## 2. Frontend Build-Time Variables (`frontend/.env`)
> **SECURITY RULE:** Every `VITE_*` variable is compiled into public browser JavaScript. **Never** put passwords, JWT secrets, database URLs, or private API keys in `VITE_*` variables.

| Variable | Description |
| --- | --- |
| `VITE_API_BASE_URL` | Public backend API URL (e.g. `https://api.yourdomain.com`, or empty string when Nginx proxies `/api` on same origin). |
| `VITE_API_PREFIX` | `/api` (default). |
| `VITE_USE_MOCK_DATA` | Must be `false` in production. |
| `VITE_GOOGLE_CLIENT_ID` | Public Google OAuth Web Client ID (leave empty until Google OAuth is activated post-deployment). |
