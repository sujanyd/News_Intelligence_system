# Parallax Production Upgrade: Architecture, Security & User/Admin Portals

**Date:** 30 November 2026  
**Status:** Implemented & Verified  
**Branch:** `feat/production-user-admin-platform`

---

## 1. Executive Summary

The Parallax Multi-Source News Intelligence System has been upgraded from a single-user prototype into a production-grade, multi-user platform. The upgrade implements:
1. **User Portal**: Personal intelligence workspaces featuring private article bookmarks, multi-article research collections, analytical notes, customizable preferences, and user-submitted feedback/discrepancy reports.
2. **Admin Portal**: Operational controls providing real-time platform metrics (active users, indexed articles, grouped events, source status), user account lifecycle controls (activation/suspension), runtime system parameter controls, and an append-only audit trail.
3. **Enterprise Security & RBAC**: Strict separation of roles (`USER` vs `ADMIN`), Argon2id password hashing, rotating refresh token sessions stored as SHA-256 hashes, short-lived JWT access tokens, single-use password reset tokens, and CLI bootstrapping for initial administrative elevation.
4. **Strict Schema Preservation**: All 21 original analytical tables, historical records, and Qdrant vector embeddings were preserved without loss or regression. 15 new additive tables were created and tracked with Alembic revision `0003_auth_user_admin_tables`.

---

## 2. Database Schema Additions

A total of 15 new tables were added to the existing 21 tables (total 36 tables):

### Authentication & Identity
- `users`: Primary account credentials, roles (`USER`, `ADMIN`), account status (`active`, `suspended`, `pending_verification`), MFA flags, and verification timestamps.
- `user_sessions`: Active sessions tracking user-agent, IP, expiration, last-used timestamp, and SHA-256 hashed refresh tokens.
- `email_verification_tokens`: Single-use cryptographic hashes for email validation.
- `password_reset_tokens`: Single-use cryptographic hashes with automatic invalidation upon use or password change.

### User Research Workspace
- `user_preferences`: Theme, notification settings, language, and display parameters.
- `user_bookmarks`: Private saved articles linked to `articles.id` with unique constraint per user.
- `user_collections`: User-created research folders.
- `collection_articles`: Many-to-many join table connecting articles to collections.
- `user_notes`: Freeform annotations linked to specific articles.
- `user_feedback`: User-submitted error reports, grouping corrections, and bias feedback.

### Operations & Administrative
- `admin_audit_logs`: Immutable, append-only ledger recording all sensitive administrative actions (`actor_user_id`, `action`, `resource_type`, `sanitized_change_summary`, `ip_address`).
- `system_settings`: Key-value runtime platform configuration editable by administrators.
- `ingestion_job_runs`: Execution logs tracking articles collected, duplicates skipped, and feed errors.
- `ai_usage_logs`: Token consumption and estimated inference cost auditing.

---

## 3. Security Implementation

### Cryptographic Primitives
- **Password Hashing**: Argon2id via `argon2-cffi` (`PasswordHasher`), using modern memory-hard and compute-hard parameters.
- **Access Tokens**: Short-lived JWTs (default 15 minutes) signed with HMAC-SHA256 containing subject ID and role.
- **Refresh Tokens**: 48-byte URL-safe cryptographic tokens. The plain token is sent only once to the client; the database stores only `SHA-256(raw_token)`. Each refresh request rotates the token and invalidates the previous hash.
- **Password Reset**: 32-byte cryptographic single-use token valid for 2 hours, hashed with SHA-256 in the database.

### Role-Based Access Control (RBAC)
- `get_current_user`: Validates JWT signature, checks expiration, and ensures user is not suspended.
- `require_admin`: Strictly enforces `user.role == UserRole.ADMIN`, returning HTTP 403 Forbidden to regular users.
- Self-registration is strictly restricted to `USER` role.
- The initial administrator is securely provisioned via CLI:
  ```bash
  PYTHONPATH=. python scripts/bootstrap_admin.py --email admin@parallax.news --password "SecurePass" --name "Parallax Admin"
  ```

---

## 4. API Endpoints Reference

### Authentication (`/api/v1/auth`)
- `POST /register`: Self-registration (`USER` role only).
- `POST /login`: Authenticates credentials; returns JWT access token + refresh token.
- `POST /refresh`: Rotates refresh token and issues fresh access token.
- `POST /logout`: Revokes current session refresh token.
- `POST /logout-all`: Revokes all active sessions for authenticated user.
- `GET /me`: Returns profile of authenticated user.
- `POST /change-password`: Updates password and revokes all other sessions.
- `POST /forgot-password`: Issues single-use password reset token.
- `POST /reset-password`: Validates single-use token and resets password.

### User Workspace (`/api/v1/workspace`)
- `GET /preferences` & `PUT /preferences`: Manage user preferences.
- `PUT /profile`: Update user display name.
- `GET /bookmarks`, `POST /bookmarks`, `DELETE /bookmarks/{article_id}`: Manage bookmarks.
- `GET /collections`, `POST /collections`, `GET /collections/{id}`, `DELETE /collections/{id}`: Research folders.
- `POST /collections/{id}/articles`, `DELETE /collections/{id}/articles/{article_id}`: Manage collection items.
- `GET /notes/article/{id}`, `POST /notes`, `PUT /notes/{id}`, `DELETE /notes/{id}`: Article annotations.
- `POST /feedback` & `GET /feedback/my`: Submit and view feedback.

### Admin Portal (`/api/v1/admin`)
- `GET /overview`: Platform metrics (users, articles, events, sources).
- `GET /users` & `PUT /users/{id}`: User list, role changes, and account activation/suspension.
- `GET /settings` & `PUT /settings/{key}`: Runtime system settings.
- `GET /audit-logs`: Append-only immutable administrative audit logs.
- `GET /feedback` & `PUT /feedback/{id}/resolve`: Triage and resolve user feedback.

---

## 5. Verification & Test Results

- **Backend Test Suite**: **270 passed, 0 failed** (including 266 existing tests + 4 new auth & RBAC tests).
- **Frontend Test Suite**: **416 passed, 0 failed** across all 24 test suites.
- **Frontend Build**: `npm run build` completed cleanly, generating optimized production bundles.
- **Database Status**: PostgreSQL 18.6 schema verified with all 36 tables intact.
