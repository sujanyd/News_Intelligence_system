# 06 — Existing News Intelligence Pipeline Regression Results

**Objective:** Verify zero regression across the original Parallax news intelligence workflow after all security, auth, RBAC, and portal hardening changes.

## 1. Automated Regression Suite Execution

Command: `PYTHONPATH=. .venv/bin/pytest tests/ -q`  
Result: **293 passed, 2 skipped, 0 failed** (exit code `0`).  
*(Note: The 2 skipped tests are pre-existing optional live-network/external tests skipped in offline test mode.)*

Command: `cd frontend && npm test -- --run`  
Result: **25 test files passed, 422 tests passed, 0 failed** (exit code `0`).

## 2. Pipeline Stage Verification Matrix

| Pipeline Stage | Test Module(s) | Status | Key Guarantees Preserved |
| --- | --- | --- | --- |
| RSS Feed Ingestion & URL Normalization | `tests/test_rss_ingestion.py` | **PASS** | Canonical URL stripping (`utm_*`, `fbclid`), retries, backoff, permanent 4xx handling, plus new SSRF & size caps. |
| Text Preprocessing | `tests/test_text_preprocessing.py` | **PASS** | Meaning-preserving cleaning without mutating raw article content. |
| Duplicate Detection (Exact & Near) | `tests/test_comparison_and_reports.py`, `tests/test_rss_ingestion.py` | **PASS** | SHA-256 content hash + canonical URL uniqueness + savepoint concurrency handling. |
| Semantic Embeddings (384d `all-MiniLM-L6-v2`) | `tests/test_semantic_embeddings.py`, `tests/test_article_embeddings.py` | **PASS** | Real 384-dim semantic vectors verified; mock embeddings blocked in `ENVIRONMENT=production`. |
| Vector Search (Qdrant Cosine) | `tests/test_vector_db_and_similarity.py` | **PASS** | Persistent local Qdrant verified (`53` points, `384d`, Cosine); self-exclusion & ranked retrieval intact. |
| Article Matching (`SAME` / `RELATED` / `DIFFERENT`) | `tests/test_article_matching.py` | **PASS** | Similarity score kept distinct from classification confidence. |
| Story & Event Grouping + Event Time | `tests/test_story_event_grouping.py`, `tests/test_parallax_improvements.py` | **PASS** | Preserves distinction between `published_at`, `retrieved_at`, and `event_time`. |
| Content Extraction (Topics, Entities, Aliases, Facts, Quotes) | `tests/test_content_extraction.py`, `tests/test_entities.py` | **PASS** | Entity alias resolution, fact claims, and quoted attributions preserved. |
| Tone & Framing Analysis | `tests/test_tone_and_framing.py` | **PASS** | Tone reported descriptively with evidence offsets — never framed as proof of bias. |
| Political Presentation Signals | `tests/test_political_signal.py` | **PASS** | Signals reported with source evidence — never presented as definitive publisher ideology. |
| AI-Generated-Text Likelihood | `tests/test_ai_detection.py` | **PASS** | Presented as probabilistic likelihood estimate, not proof of AI authorship. |
| Publisher Comparisons & Evidence Reports | `tests/test_comparison_and_reports.py` | **PASS** | Side-by-side comparison and evidence-cited report generation & downloads intact. |
| Request Guard & Database Integrity | `tests/test_request_guard.py`, `tests/test_database.py`, `tests/test_migrations.py` | **PASS** | Overflow integers & NUL bytes rejected with `422`; all FK & unique constraints verified. |
| RSS Periodic Scheduler | `tests/test_scheduler.py` | **PASS** | Lifecycle, async lock, and new PostgreSQL advisory lock verified. |
