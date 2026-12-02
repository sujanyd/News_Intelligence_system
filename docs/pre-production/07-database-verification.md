# 07 — PostgreSQL & Qdrant Persistence Verification Report

## 1. Single-Database Architecture Confirmed
- All news intelligence tables, user authentication tables, workspace tables, and admin portal tables reside inside the single PostgreSQL database (`news_bias_db`, PostgreSQL 18.6).
- **Zero existing records were deleted or reset** during the audit or migration upgrade.

## 2. Live PostgreSQL Schema & Data Parity

| Check | Result |
| --- | --- |
| Engine | PostgreSQL 18.6 (`aarch64-apple-darwin24.6.0`), Psycopg 3 |
| Active Tables | **36 tables** (all core news intelligence, auth, workspace, admin, and `alembic_version`) |
| Applied Alembic Revision | `0004_oauth_columns_and_indexes (head)` |
| Connection Pooling | Configured in `app/db/session.py` (`pool_pre_ping=True`, `pool_size=10`, `max_overflow=20`, `pool_timeout=30`, `pool_recycle=1800`) |
| Preserved Row Counts | `articles=224`, `news_sources=67`, `stories=9`, `events=20`, `article_embeddings=38`, `news_comparisons=11`, `reports=3`, `users=3` |

## 3. Migration 0004 & Disposable Full-Chain Migration Verification
- **Defect Resolved (DEF-10):** Migration `0003` previously omitted `auth_provider`, `provider_user_id`, and `avatar_url` present on `app/models/user.py`.
- Added idempotent migration `alembic/versions/0004_oauth_columns_and_indexes.py` adding the OAuth columns and security indexes (`ix_users_provider_user_id`, `ix_users_account_status`).
- **Fresh Migration Test (Disposable PostgreSQL DB `news_bias_mig_verify`):**
  - `alembic upgrade head` (`0001 -> 0002 -> 0003 -> 0004`): **PASS** in `0.56 s`, created all `36` tables with complete `users` columns.
  - `alembic downgrade 0003_auth_user_admin_tables` -> `alembic upgrade head`: **PASS** (rollback and re-upgrade verified).
  - Disposable DB cleanly dropped afterward.

## 4. Persistent Qdrant Vector Store Verification
- **Live Persistent Storage:** `./qdrant_data`
- **Collection:** `article_embeddings`
- **Point Count:** `53` vectors
- **Dimensions & Distance:** `384` dimensions, `Cosine` distance (compatible with `sentence-transformers/all-MiniLM-L6-v2`).
- **Production Guard:** `settings.validate_production_config()` blocks startup if `QDRANT_URL=":memory:"` or `EMBEDDING_PROVIDER="mock"` when `ENVIRONMENT=production`.
- **Re-indexing Recovery Procedure:** If vector storage is lost, rebuild all embeddings from PostgreSQL via:
  ```bash
  PYTHONPATH=. .venv/bin/python scripts/reindex_embeddings.py
  ```
- **Production Deployment Note:** Use the dedicated Qdrant container in `docker-compose.prod.yml` (with `QDRANT_API_KEY` set and bound strictly to the internal network) rather than local file-backed storage when scaling beyond one backend process.
