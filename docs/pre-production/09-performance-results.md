# 09 — Controlled Performance & Concurrent User Testing Results

**Tool:** `scripts/load_test.py` (`httpx.AsyncClient`, non-destructive read workload)  
**Environment:** Single local `uvicorn` worker (`DEBUG=False`, `RSS_SCHEDULER_ENABLED=False`, `RATE_LIMIT_ENABLED=True`) connected to live PostgreSQL 18.6 (`news_bias_db`, 224 articles, 67 sources, 20 events, 9 stories, 11 comparisons, 3 reports) and persistent local Qdrant (`./qdrant_data`, 53 vectors).  
**Workload Mix:** `/health/live`, `/health/ready`, `/api/v1/dashboard/summary`, `/api/v1/articles?limit=20`, `/api/v1/stories?limit=20`, `/api/v1/sources`, `/api/v1/comparisons`, `/api/v1/reports`.

---

## 1. Bottleneck Discovered & Fixed During Load Testing (DEF-19 — P1)

- **Initial Run (Before Fix, `DB_POOL_SIZE=10`, `DB_MAX_OVERFLOW=20` -> 30 connections):**
  - 10 concurrent users: `50/50 HTTP 200`, `436.2 RPS`, `p95=59.4 ms`
  - 50 concurrent users: `200/200 HTTP 200`, `360.2 RPS`, `p95=235.6 ms`
  - **100 concurrent users:** Deadlocked with `sqlalchemy.exc.TimeoutError: QueuePool limit of size 10 overflow 20 reached, connection timed out, timeout 30.00`.
- **Root Cause:** FastAPI's AnyIO worker threadpool defaults to `40` threads. When `pool_size + max_overflow` (`30`) was smaller than `40`, burst concurrency filled all 40 worker threads waiting on DB checkout, starving the `finally: db.close()` dependency teardown from returning checked-out connections.
- **Fix Applied (`app/core/config.py`, `.env.example`):** Increased default pool capacity to `DB_POOL_SIZE=20, DB_MAX_OVERFLOW=30` (`50` max connections > `40` AnyIO worker threads).

---

## 2. Final Verified Benchmark Results (After Fix)

| Concurrency | Total Requests | Elapsed (s) | RPS | p50 Latency | p95 Latency | p99 Latency | HTTP 200 | Error Rate |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **10 users** | 50 | `0.114 s` | **437.4** | `13.0 ms` | **`60.0 ms`** | `63.0 ms` | `50 / 50` | **`0.00%`** |
| **50 users** | 200 | `0.599 s` | **334.1** | `110.2 ms` | **`246.1 ms`** | `288.8 ms` | `200 / 200` | **`0.00%`** |
| **100 users** | 300 | `1.856 s` | **161.6** | `245.7 ms` | **`1258.1 ms`** | `1503.8 ms` | `300 / 300` | **`0.00%`** |

### Per-Endpoint p95 Latency Breakdown
- **At 10 concurrent users:** `health_live: 44.4 ms`, `health_ready: 54.5 ms`, `dashboard: 63.0 ms`, `articles: 57.8 ms`, `stories: 60.0 ms`, `sources: 57.8 ms`, `comparisons: 62.8 ms`, `reports: 56.9 ms`.
- **At 50 concurrent users:** `health_live: 240.5 ms`, `health_ready: 184.9 ms`, `dashboard: 258.4 ms`, `articles: 241.2 ms`, `stories: 262.4 ms`, `sources: 182.1 ms`, `comparisons: 190.2 ms`, `reports: 234.2 ms`.
- **At 100 concurrent users:** `health_live: 1423.8 ms`, `health_ready: 712.1 ms`, `dashboard: 1269.7 ms`, `articles: 1370.7 ms`, `stories: 1381.1 ms`, `sources: 1265.0 ms`, `comparisons: 1378.2 ms`, `reports: 1223.3 ms`.

## 3. Capacity Assessment & Bottlenecks
- **Target Compliance:**
  - Up to **50 concurrent users** on a **single uvicorn process**: meets ALL targets (`p95 = 246.1 ms < 500 ms`, `dashboard p95 = 258.4 ms < 2000 ms`, `0.00%` error rate).
  - At **100 concurrent users** on a single uvicorn process: `0.00%` errors and zero pool deadlocks, but p95 rises to `1258 ms` due to single-process 40-thread AnyIO queuing.
  - **500 & 1,000 concurrent users:** **NOT RUN** (not supported on a single local laptop worker; requires multi-worker staging infrastructure with external Qdrant server + PgBouncer).
- **Scaling Recommendation:** Run `2–4` uvicorn workers behind Nginx/Cloud LB with external Qdrant server (`QDRANT_URL=http://qdrant:6333`), `RSS_SCHEDULER_ENABLED=False` on extra replicas, and Redis-backed rate limiting before scaling past 100 sustained concurrent users.
- **AI Processing Cost:** Local `sentence-transformers` (`all-MiniLM-L6-v2`) + local heuristic tone/framing/political/AI-detection incur **$0.00 external API cost** (CPU/RAM compute only). If `openai` or `gemini` embedding providers are later enabled, `AI_DAILY_USER_QUOTA` (`150/day`) and `AI_DAILY_GLOBAL_QUOTA` (`3000/day`) cap runaway spending.
