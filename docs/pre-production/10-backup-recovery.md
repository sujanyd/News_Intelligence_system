# 10 — Backup, Restore & Disaster Recovery Verification

## 1. Executed Backup & Restore Evidence (Non-Destructive)

### A. PostgreSQL Logical Backup & Full Restore
- **Target:** `news_bias_db` (PostgreSQL 18.6) -> restored into isolated disposable DB `news_bias_restore_verify`, verified for 100% parity, then disposable DB dropped.
- **Backup (`pg_dump`):** `257.8 KB` SQL archive completed in **`0.99 s`**.
- **Restore (`psql -v ON_ERROR_STOP=1`):** Full restore completed in **`0.16 s`**.
- **Schema & Row Parity Verified:**
  - Tables: `36 / 36` matched identically.
  - Row counts: `users=3`, `articles=224`, `news_sources=67`, `stories=9`, `events=20`, `article_embeddings=38`, `news_comparisons=11`, `reports=3` (100% match).

### B. Qdrant Vector Storage Snapshot & Restore
- **Target:** `./qdrant_data` -> copied to `/tmp/parallax_qdrant_restore_verify`, opened via fresh `QdrantClient`, verified collection & vector search, then temp copy deleted.
- **Snapshot Copy Time:** **`0.002 s`** (`53` vectors, `384` dimensions, `Cosine`).
- **Post-Restore Semantic Retrieval:** Top-hit cosine score `1.0000` on self-query.

### C. Vector Index Reconstruction from PostgreSQL
If Qdrant storage is ever lost completely, rebuild all vectors from PostgreSQL records:
```bash
PYTHONPATH=. .venv/bin/python scripts/reindex_embeddings.py
```

## 2. Production Backup & Rollback Procedures

### Daily Automated PostgreSQL Backup (Example Cron)
```bash
pg_dump --format=custom --no-owner --file="/backups/parallax_$(date +%F_%H%M).dump" "$DATABASE_URL"
```

### Restore Procedure
```bash
createdb parallax_restored
pg_restore --no-owner --dbname=parallax_restored /backups/parallax_YYYY-MM-DD_HHMM.dump
```

### Alembic Migration Rollback Strategy
```bash
alembic downgrade -1   # Tested cleanly for 0004_oauth_columns_and_indexes -> 0003_auth_user_admin_tables
```

## 3. Recovery Objectives (Measured Baseline)
- **Measured Local RTO (DB + Qdrant restore):** `< 5 seconds` at current dataset size (~224 articles, 53 vectors); expect `1–5 minutes` as corpus grows to 100k+ articles.
- **Recommended Production RPO:** Daily full backups + WAL/PITR archiving (managed Postgres) for `< 5 minute` RPO.
- **Retention Policy:** 7 daily backups, 4 weekly backups, 3 monthly backups (encrypted at rest).
