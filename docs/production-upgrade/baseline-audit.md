# Baseline Audit & Architectural Blueprint
**Date**: 30 November 2026  
**Project**: Parallax Multi-Source News Intelligence System  
**Feature Branch**: `feat/production-user-admin-platform`  
**Status**: Baseline Verified — 0 Pre-existing Failures  

---

## 1. Executive Summary

This document establishes the repository baseline, architectural inventory, and implementation strategy for upgrading Parallax into a production-ready, multi-user platform with distinct **User** and **Admin** portals.

Prior to creating any new code or migrations, comprehensive automated test suites and production builds were executed across the entire repository:
- **Backend Tests**: **266 passed, 0 failed** in 29.56s across 18 test modules.
- **Frontend Tests**: **416 passed, 0 failed** in 1.91s across 24 test files.
- **Frontend Production Build**: Clean Vite production bundle (`dist/assets/index-BU-eVjBq.js` 428.41 kB, `index-7uUGNMgz.css` 83.18 kB) with 0 errors.
- **Working Tree**: Clean, verified, and safely branched to `feat/production-user-admin-platform`.

All 21 existing database tables, the SentenceTransformers `all-MiniLM-L6-v2` embedding pipeline, persistent Qdrant vector storage, APScheduler RSS background jobs, and existing React 19 visual newspaper UI will be strictly preserved without destructive changes.

---

## 2. Existing System Inventory

### 2.1 Backend Architecture & API
- **Framework**: FastAPI (Python 3.12.13) with Pydantic v2 schemas.
- **Database**: PostgreSQL 18.6 managed with SQLAlchemy 2.0 and Alembic migrations.
- **Vector Search**: Qdrant Persistent Client (`./qdrant_data`), collection `article_embeddings`, 384 dimensions, Cosine distance metric.
- **NLP / ML Engines**:
  - Sentence Transformers (`all-MiniLM-L6-v2`) for headline and body embeddings.
  - Custom rule-based and regex extraction engines for topics, entities, facts, and quotes (`app/services/content_extraction.py`).
  - Canonical entity & context-aware alias resolution (`app/services/entities.py`).
  - Event-time extraction and timeline disagreement reconciliation (`app/services/event_time.py`).
  - Tone, headline framing, and political presentation signal analysis (`app/services/tone_framing.py`, `app/services/political_signal.py`).
  - Statistical AI text detection (`app/services/ai_detection.py`) based on sentence pacing burstiness and vocabulary entropy.
  - Multi-signal article matcher and pairwise classifier (`app/services/matching.py`).
  - Story and event grouping service (`app/services/story_grouping.py`).
  - Comparative intelligence engine & Markdown briefing synthesizer (`app/services/comparison.py`, `app/services/report.py`).
- **Existing API Groups**:
  - `/api/v1/health`
  - `/api/v1/sources`
  - `/api/v1/articles`
  - `/api/v1/embeddings`
  - `/api/v1/matches`
  - `/api/v1/stories`
  - `/api/v1/events`
  - `/api/v1/ingestion` (and `/scheduler`)
  - `/api/v1/comparisons`
  - `/api/v1/reports`
  - Dual routing: Legacy `/api/*` mirror routes configured for compatibility.

### 2.2 Database Schema (21 Existing Tables)
1. `news_sources`
2. `stories`
3. `events`
4. `articles`
5. `article_embeddings`
6. `article_matches`
7. `article_analyses`
8. `analysis_topics`
9. `analysis_facts`
10. `analysis_quotes`
11. `entities`
12. `entity_aliases`
13. `analysis_entities`
14. `analysis_framing_signals`
15. `ai_detection_results`
16. `news_comparisons`
17. `comparison_articles`
18. `comparison_coverages`
19. `comparison_evidences`
20. `comparison_political_signals`
21. `reports`

---

## 3. Production Architecture Extensions

To support secure multi-user tenancy and distinct User vs Admin portals, the following non-destructive extensions will be introduced:

```mermaid
flowchart TD
    subgraph Client["Frontend (React 19)"]
        Landing["Public Landing Page (/)"]
        AuthUI["Auth Pages (/login, /register, etc.)"]
        UserPortal["User Portal (/app/*)"]
        AdminPortal["Admin Portal (/admin/*)"]
    end

    subgraph Security["Security & Access Boundary"]
        CORS["CORS & Request Guard"]
        RateLimit["Rate Limiting & Anti-Brute Force"]
        AuthMiddleware["JWT / Session Auth Dependency"]
        RBAC["RBAC (USER vs ADMIN)"]
        OwnershipGuard["Resource Ownership Enforcer"]
    end

    subgraph API["FastAPI Backend (/api/v1)"]
        PublicAPI["Public News Intelligence APIs"]
        UserAPI["Personal Workspace APIs (/bookmarks, /collections, etc.)"]
        AdminAPI["Administrative & Operational APIs (/admin/*)"]
    end

    subgraph Storage["Persistent Storage"]
        PG["PostgreSQL (21 Existing + Auth/User/Admin Tables)"]
        Qdrant["Persistent Qdrant Vector Store"]
    end

    Client --> Security
    Security --> API
    API --> Storage
```

### 3.1 New Normalized Database Tables (Additive Only)
- **`users`**: Authentication credentials, roles (`USER`, `ADMIN`), account status (`active`, `suspended`, `pending_verification`), MFA configuration.
- **`user_sessions`**: Refresh token hashes, session tracking, device tracking, revocation status.
- **`password_reset_tokens`**: Cryptographic one-time token hashes with time-limited expirations.
- **`email_verification_tokens`**: Token hashes for email verification.
- **`user_preferences`**: User personalization (theme, language, notification preferences, default view).
- **`user_bookmarks`**: Private saved articles with unique constraints `(user_id, article_id)`.
- **`user_collections`**: User-defined research binders/collections.
- **`collection_articles`**: Articles mapped to research collections with unique constraints `(collection_id, article_id)`.
- **`user_notes`**: Private research notes attached to articles.
- **`user_feedback`**: User-submitted feedback/corrections with status tracking.
- **`admin_audit_logs`**: Append-only administrative action ledger (`actor_user_id`, `action`, `resource_type`, `sanitized_change_summary`).
- **`system_settings`**: Platform operational configuration (maintenance mode, collection frequencies, feature flags).
- **`ingestion_job_runs`**: Historical background ingestion execution records.
- **`ai_usage_logs`**: Token accounting and cost attribution for AI operations.

### 3.2 Authentication & Security Architecture
- **Hashing**: Argon2id via `pwdlib` or standard PBKDF2/Argon2.
- **Tokens**: Short-lived JWT Access Tokens (15-30 min) + Long-lived rotating Refresh Tokens stored as SHA-256 hashes in `user_sessions`.
- **RBAC Roles**: Exactly two roles: `USER` and `ADMIN`. Public registration defaults strictly to `USER`.
- **CLI Bootstrap**: Dedicated administrative command `scripts/bootstrap_admin.py` to securely provision the initial administrator without exposing public endpoints.
- **Protection**:
  - `get_current_user`
  - `require_authenticated_user`
  - `require_active_user`
  - `require_admin`
  - `require_resource_owner`

---

## 4. Phase-by-Phase Execution Plan

1. **Phase 1: Database Extensions & Authentication**
   - Create models for users, sessions, tokens, preferences, and workspaces.
   - Implement password hashing, JWT generation, login, registration, password reset, and session revocation.
2. **Phase 2: Role-Based Access Control & Resource Ownership**
   - Implement security dependencies, admin checks, resource ownership checks, and CLI admin bootstrap.
3. **Phase 3: User Portal & Personal Workspace**
   - Implement bookmarking, custom collections, private notes, user preferences, and feedback endpoints.
   - Build frontend User Portal pages and navigation.
4. **Phase 4: Admin Portal & Operational Controls**
   - Build administrative management endpoints for users, sources, articles, jobs, audit logs, and settings.
   - Build frontend Admin Portal with operational metrics, tables, and controls.
5. **Phase 5: Security, Privacy, Quotas & Scalability**
   - Rate limiting, SSRF protection on feeds, security headers, input sanitization, and quota tracking.
6. **Phase 6: Monitoring & Deployment Preparation**
   - Health endpoints (`/health/liveness`, `/health/readiness`, `/health/diagnostic`), Dockerfiles, Compose, and production guides.
7. **Phase 7: Comprehensive Testing & Verification**
   - Unit tests, security tests, RBAC tests, frontend tests, and regression verification.
