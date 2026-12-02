# 02 — Authentication Production Readiness Audit

**Status:** HARDENED & VERIFIED (Email Delivery: **BLOCKED** pending SMTP configuration; Google OAuth: **DISABLED BY DESIGN** until production domain setup)

## 1. Controls Implemented & Verified

| Requirement | Status | Implementation & Evidence |
| --- | --- | --- |
| Password hashing (Argon2id) | **PASS** | `argon2.PasswordHasher()` in `app/core/security.py`; verified `$argon2id$` prefix in DB; never plaintext; never serialized in responses. |
| Public registration role enforcement | **PASS** | `UserRegisterRequest` uses `extra="forbid"`; `POST /api/v1/auth/register` always assigns `UserRole.USER`. Mass assignment of `role: ADMIN` rejected (`422`). |
| Short-lived JWT access tokens | **PASS** | Default 15 minutes (`ACCESS_TOKEN_EXPIRE_MINUTES=15`), signed HS256, embeds `sid` (session ID) and `mfa_verified`. |
| Refresh token storage | **PASS** | Stored exclusively as SHA-256 hashes in `user_sessions`; issued to browser via `HttpOnly`, `SameSite=Lax`, `Secure` (auto-enabled in prod) cookie `parallax_refresh_token`. Frontend no longer stores refresh tokens in `localStorage`. |
| CSRF protection | **PASS** | Double-submit cookie (`parallax_csrf_token`) compared in constant time (`hmac.compare_digest`) against `X-CSRF-Token` header on cookie-based `/refresh` and `/logout`. Missing CSRF header verified to return `403`. |
| Refresh token rotation & replay detection | **PASS** | Rotation revokes prior `UserSession` row and inserts a new row. Replaying any previously rotated token immediately revokes **all** active sessions for that user and returns `401`. |
| Immediate session revocation | **PASS** | `get_current_user` verifies `sid` against `user_sessions.revoked_at` & `expires_at`. Logout, logout-all, password change, password reset, suspension, and admin demotion immediately invalidate existing JWTs. |
| Brute-force & auth rate limiting | **PASS** | `RateLimiterStore` in `app/core/rate_limit.py` enforces per-IP auth rate limits and per-`(ip, email)` failed-login lockouts returning `429 Too Many Requests` + `Retry-After`. |
| Administrator & User TOTP MFA | **PASS** | RFC 6238 6-digit TOTP (`POST /auth/mfa/setup`, `/mfa/enable`, `/mfa/verify`, `/mfa/disable`). MFA-enabled accounts receive `403 mfa_required` challenge until verified; `require_admin` enforces `mfa_verified` when MFA is enabled. |
| Password reset anti-enumeration | **PASS** | `POST /auth/forgot-password` returns uniform generic response and **never leaks `dev_reset_token`**. Single-use `PasswordResetToken` verified to expire, reject replay, and revoke all active sessions on reset. |
| Email verification token lifecycle | **PASS** | `POST /auth/verify-email` validates single-use `EmailVerificationToken` and rejects replay (`400`). |
| Transactional email delivery | **BLOCKED** | No SMTP/email provider is configured (`SMTP_HOST` empty). `GET /auth/config` reports `email_delivery_configured: false`; `POST /auth/resend-verification` returns `503 Service Unavailable` honestly rather than fabricating delivery. |
| Google OAuth preparation | **VERIFIED (DISABLED)** | All simulated/fake popup flows removed. `GoogleLoginRequest` strictly requires `credential` (`extra="forbid"`). Returns `503` until `GOOGLE_CLIENT_ID` is configured; verifies RS256 signature against Google JWKS; blocks automatic local email takeover (`409`); never bypasses MFA. |

## 2. Automated Verification Evidence
- Executed `PYTHONPATH=. .venv/bin/pytest tests/test_preproduction_security_and_isolation.py tests/test_auth_and_admin.py -q` — all authentication, cookie/CSRF, replay, MFA, reset, verification, and Google security tests passed.
- Executed `cd frontend && npm test -- --run` — `src/tests/AuthAndPortals.test.jsx` verified hidden Google button when disabled, MFA challenge rendering, and zero refresh-token storage in `localStorage` or `sessionStorage`.
