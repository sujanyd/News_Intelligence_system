# Final End-to-End Test Report

Project: Multi-Source News Intelligence System.
Planned date: 14 November 2026. Carried out on 15 November 2026 by Person B
(sahitya0xsingh), starting from `main` at `34bfcb3`. That includes Person A's (sujanyd)
infrastructure commit `889fb03` and backend tests `e84a5d3`.

Every result below was produced by a command, request or browser action that was
actually run. Where a stage used test data made by hand (seeded), it says so.

## 1. Architecture tested

| Part | Setup used |
| --- | --- |
| Database | PostgreSQL 16 (Docker, fresh volume), 21 tables, 26 foreign keys |
| Vector store | Qdrant, file storage on disk (`QDRANT_PATH`), collection `article_embeddings` |
| Embeddings | `sentence-transformers`, `all-MiniLM-L6-v2`, 384 dimensions |
| Backend | FastAPI (`uvicorn`), routes under `/api` and `/api/v1`, RSS scheduler on (every 60 minutes) |
| Frontend | React 19 + Vite 8 dev server, `VITE_API_BASE_URL=http://127.0.0.1:8001`, `VITE_USE_MOCK_DATA=false` |
| Data | Real RSS feeds: BBC News, The Guardian, TechCrunch, NPR News (Reuters fails, see stage 1 and scenario G) |

Database, Qdrant data and backend logs were kept apart from Person A's machine and
removed after the run.

## 2. Infrastructure results

| Check | Result | Evidence |
| --- | --- | --- |
| PostgreSQL connection | Pass | Backend started, `/health` 200; Person A's live PostgreSQL test passed against this database |
| Migrations (`alembic upgrade head`) on an empty database | **Failed, then fixed** | `value too long for type character varying(32)` (bug 1). After the fix: 21 tables, head revision recorded, a second run does nothing |
| All 21 tables | Pass | `news_sources, stories, events, articles, article_embeddings, article_matches, article_analyses, analysis_topics, analysis_entities, analysis_facts, analysis_quotes, analysis_framing_signals, entities, entity_aliases, news_comparisons, comparison_articles, comparison_evidences, comparison_coverages, comparison_political_signals, ai_detection_results, reports` |
| Persistent Qdrant | Pass | 83 points in Qdrant's storage file. The file was last written when the embeddings were made and was **not** rewritten at restart, so the vectors came from disk, not from the startup warm-up. Similar-article results were identical before and after the restart (for example 7 → 34 at 0.903) |
| 384-dimensional embeddings | Pass | `embeddings_generated: 83`, every vector `dimensions: 384`, model `all-MiniLM-L6-v2` |
| RSS scheduler | Pass | First automatic run 5 s after start: 83 articles inserted. After the restart it ran again and inserted 0 (all duplicates) |
| Backend startup | Pass | Started 3 times (first start, restart, fixed code) |
| Frontend startup | Pass | Vite dev server; production build `vite build` exit 0 |
| Persistence after restart | Pass | The backend was stopped and the PostgreSQL container restarted. All counts were unchanged: 86 articles, 83 embeddings, 313 matches, 50 stories, 82 events, 84 analyses, 84 AI results, 1 comparison, 1 report |

## 3. Workflow stage results

All stages used the real articles collected by the scheduler (83 articles).
Stages 9, 19, 20 and 21 were done through the React app. The others were done
through the backend API and checked in PostgreSQL and React.

| # | Stage | Result | What was seen |
| --- | --- | --- | --- |
| 1 | Collect RSS articles | Pass | Scheduler: 5 feeds tried, 4 succeeded, 83 inserted; Reuters failed with HTTP 404 |
| 2 | Normalize and preprocess | Pass, with a limit | All 83 have canonical URL, content hash, availability, publication and collection times. Limit: BBC tracking parameters (`at_medium`, `at_campaign`) are not removed (only `utm_*`, `fbclid`, `gclid` and similar are) |
| 3 | Exact duplicates | Pass | A second collection run inserted 0 and skipped 83 duplicates; scenario C |
| 4 | Near duplicates | **Pass after fix** | Run on all 83 articles (none found, which is correct for this data); scenario C3 failed before bug 2 was fixed |
| 5 | Semantic embeddings | Pass | 83 real 384-dimensional embeddings |
| 6 | Store in Qdrant | Pass | 83 points on disk = 83 embedding rows |
| 7 | Retrieve similar articles | Pass | `GET /similarity/article/{id}` returned 200 for all 83 |
| 8 | SAME / RELATED / DIFFERENT | Pass, accuracy limited | 313 pairs: 1 SAME, 87 RELATED, 225 DIFFERENT. Same-event coverage by different publishers is often not labelled SAME (scenarios A and B) |
| 9 | Group into stories | Pass | React "Group articles": "Grouped 83 articles: 50 new stories, 33 added to existing stories, 82 new events". 16 stories have more than one article |
| 10 | Group into events | **Partial** | 82 events for 83 articles: only 1 event holds two articles. Because SAME is rarely given, same-event articles go into separate events |
| 11 | Event timelines | **Partial** | 50 events have a time, but it is the first article's **publication date** with precision `date`. 32 events are `unknown`. No event time is read from the text; source disagreement is never flagged |
| 12 | Topics | Pass, quality limited | 362 topics. Many are single capitalised words ("Largest", "Historic", "In Lisbon") |
| 13 | Entities | Pass, quality limited | 161 links, 127 entities. Types are often wrong ("Gaza Strip" and "Delray Beach" as PERSON). Entity aliases: **0 rows** (row 18 below) |
| 14 | Facts | Pass, quality limited | 50 facts; some are cut at a decimal point ("…355mm (13.") |
| 15 | Quotes | Pass, quality limited | 40 quotes; most are short fragments in quotation marks with no speaker |
| 16 | Tone and headline framing | Pass | All 83 analysed; framing signals stored (26) |
| 17 | Political presentation signals | Pass, limited | All 83 analysed. Some office-holders are not on the backend's list (the US transport secretary was not found in the flight-suspension story) |
| 18 | AI-generated-text detection | Pass | All 83 analysed; likelihood 0.08–0.75, 1 flagged (scenario I) |
| 19 | Compare coverage | Pass | React: a comparison of 6 articles from 3 publishers (BBC, NPR, TechCrunch), saved |
| 20 | Evidence-based report | Pass | React: JSON report, 16 evidence signals, 6 political evaluations, every source article linked, downloadable |
| 21 | Display in React | Pass | Every stage above was checked in the app (section 5) |

Seeded data (made by hand, for scenarios only): articles 84, 85 (C), 86 and 91 (F),
88–90 and 92–100 (parallel-analysis check). None of it was used in stages 1–21.

## 4. Scenario results

| Scenario | Result | What happened |
| --- | --- | --- |
| A. Same event, different publishers | **Partial pass** | BBC "Philippines wins first Eurovision Song Contest Asia" and Guardian "Philippines' Carmelle wins first Eurovision contest in Asia" were classified SAME (similarity 0.768, confidence 0.891) and put in one event. React shows "= SAME", both publishers and a 2-item timeline. But other clear same-event pairs were not: BBC "Hungarian authorities uncover $20m…" vs Guardian "Hungary seizes $19.5m in cash…" came out **DIFFERENT**, and "Maintenance gone awry caused nation-wide ground stop" vs "FAA blames Friday's ground stop on 'equipment issue'" came out RELATED. Root cause: limitation 1 |
| B. Similar headlines, different events | Pass | "Cruise ship overturns after collision…" vs "Divers explore US ship sunk off Florida…" (0.612) and "LangChain hits $3B valuation" vs "ChatGPT's new Wallet…" (0.603) were correctly DIFFERENT |
| C. Identical article submitted twice (seeded from real article 77) | **Pass after fix** | C1, same URL: 409 "Article with this URL already exists". C2, same text with a new URL: exact duplicate of 77. C3, two words changed: **not detected** before the fix (bug 2), detected as `near_duplicate` (overlap 0.84) after it |
| D. Unrelated stories | Pass | The least similar pairs (0.478–0.480) are all DIFFERENT |
| E. Same event, different framing | Pass | Flight-suspension story, 6 articles from 3 publishers. React shows BLAME framing in TechCrunch and NPR and CONFLICT in BBC, the tone per article, and the evidence sentences |
| F. Insufficient content (seeded) | **Pass after fix** | Before: an article created without text was stored as `full_text` (bug 4), so React showed "Full text" next to "Content not available", and tone was reported at 88% confidence. After: stored as `headline_only`. React shows "Headline only" and "only the headline was analysed", and AI detection says "Not enough text to estimate" instead of the 5% default |
| G. RSS feed unavailable | Pass | Real: Reuters HTTP 404. The other 4 feeds were processed and React shows Reuters as "Failed" with the error. Unreachable host (custom feed): retried once, reported "Network request failed after 2 attempts"; backend stayed up |
| H. Restart and recovery | Pass (1 frontend bug fixed) | Data, embeddings and scheduler survived the restart (section 2). While the backend was down, React showed an error with "Try again" in every part of the Dashboard, and "Try again" restored everything without a page reload. The two News Collection notes stayed on "could not be loaded" until a reload (bug 5, fixed) |
| I. AI-detection review flag | Pass | Real article 66 (TechCrunch, 94-character summary) at 0.75: flagged. React shows it in the Dashboard total, the flagged panel ("75% · Needs review") and the details, with "This is not proof…", "Text checked: Only the summary the feed gave" and "Sentences checked: 2". Limitation 6: the backend flags from 2 sentences |

Parallel analysis (found during scenario E on 14 November): reproduced on purpose.
Two articles naming the same new person were analysed at the same moment: one
returned 500 (`Key (name)=(Kellendra Quoss) already exists`). After bug 3 was fixed,
3 rounds of 3 parallel requests all returned 200, with one entity row each and
no `UniqueViolation` in the log.

## 5. Frontend verification (React, real backend)

| Area | Checked in |
| --- | --- |
| Article details | All 8 sections for real articles (77, 54, 7) and seeded ones (86, 91) |
| Similar articles | Scenario A: SAME pair at the top, similarity and match confidence shown separately |
| Match labels | Scenarios A, B, D: labels match `article_matches` |
| Story and event grouping | Stage 9 in React; story 7 and event 7 pages |
| Extracted insights | Article details for 77 and 86 |
| AI detection | Scenarios F and I |
| Comparisons | Scenario E (6 articles, 3 publishers) |
| Evidence | Comparison and report evidence sections |
| Reports | JSON report: list, detail, source links, download |

Browser console: during normal use there were no errors from the app.
- The `ERR_CONNECTION_REFUSED` messages come from the deliberate backend stop in scenario H.
- Four 404s are `GET /similarity/article/{id}` for the seeded articles 86 and 91, which have
  no embeddings. The backend reports that correctly and React shows "Embeddings required".

## 6. Backend test results

Command: `pytest` in the repository (Python 3.11.9, pytest 9.2.0).

| Run | Tests | Passed | Failed | Skipped |
| --- | --- | --- | --- | --- |
| Before fixes (`main` at `34bfcb3`, SQLite) | 222 | 221 | 0 | 1 (live PostgreSQL test: no PostgreSQL configured) |
| Same live PostgreSQL test, run against this PostgreSQL | 1 | 1 | 0 | 0 |
| **After fixes** (SQLite) | 227 | 225 | 0 | 2 (the two PostgreSQL-only tests) |
| **After fixes, PostgreSQL-only tests** (`test_migrations.py`, live PostgreSQL test) | 2 | 2 | 0 | 0 |

The backend suite runs on in-memory SQLite. SQLite ignores the version-column length
and runs requests one at a time, which is why bugs 1 and 3 were never caught by it.
The new migration test runs only when `DATABASE_URL` points to PostgreSQL.

## 7. Frontend test results

Command: `npx vitest run` (Vitest 5.0.5).

| Run | Test files | Tests | Passed | Failed | Skipped |
| --- | --- | --- | --- | --- | --- |
| Final | 23 | **406** | **406** | 0 | 0 |

`npm run lint` exit 0; `npm run build` exit 0 (96 modules, 425.49 kB JS).
There are 7 React `act(...)` warnings in 6 tests. These are warnings, not failures,
and are listed in `2026-11-14-frontend-test-report.md`.

A run in the middle failed 1 test (`Dashboard shows the API error for articles and can try
again`). My new retry button was also called "Try again", so the page had two buttons
with the same name, which is a real accessibility problem. The button was renamed
"Reload collection status" and the test was not changed.

## 8. End-to-end test results

| Part | Result |
| --- | --- |
| Workflow stages (21) | 18 pass (2 of them only after fixes), 3 pass with quality limits counted in the stage notes, **2 partial** (10, 11) |
| Scenarios (9) | 6 pass, 2 pass after fixes (C, F), **1 partial pass** (A) |
| Data consistency | Pass (below) |

Data consistency (PostgreSQL queries, after all stages):

| Check | Result |
| --- | --- |
| Articles → sources, articles → events, events → stories | 0 orphans |
| Events without articles, stories without events | 0 |
| Embeddings → articles; duplicate embeddings | 0 / 0 |
| Matches → articles; self-matches; pairs stored twice | 0 / 0 / 0 |
| Analyses → articles; more than one analysis per article | 0 / 0 |
| Topics, entity links, facts, quotes, framing → analyses; links → entities; unused entities | 0 / 0 / 0 |
| AI results → articles; more than one per article | 0 / 0 |
| Comparison articles, evidence, coverage, political signals → comparisons | 0 |
| Evidence pointing to an article outside its comparison | 0 of 16 |
| Reports → comparisons; `duplicate_of` → articles | 0 / 0 |
| Articles without embedding or event | 3: only the seeded articles 84–86 (nothing embeds or groups new articles automatically, limitation 7) |

## 9. Bugs discovered and fixed

All fixes have a regression test. Each test failed without its fix and passed with it.

| # | Bug | Root cause | Fix | Regression test |
| --- | --- | --- | --- | --- |
| 1 | `alembic upgrade head` fails on an empty PostgreSQL database | Alembic's version column is VARCHAR(32); revision id `0002_remaining_tables_and_constraints` has 37 characters (SQLite ignores the length) | `alembic/env.py`: on PostgreSQL, create (or widen) `alembic_version.version_num` as VARCHAR(255) before migrating. Revision ids are unchanged, so databases already stamped keep working | `tests/test_migrations.py` (new database, upgrade head, all tables, head recorded) |
| 2 | Near-duplicate copies of newer articles are never found | Candidates were `ORDER BY id ASC LIMIT 50`: with more than 50 articles, only the 50 oldest were compared | `app/services/duplicate_detection.py`: same event; otherwise articles published within 3 days, newest first; no publication time → newest first | `test_near_duplicate_of_a_newer_article_is_found_among_many` |
| 3 | HTTP 500 when two articles naming the same new entity are analysed at the same moment | Both requests looked up the name, found nothing, and both inserted it; the second hit `ix_entities_name` | New `app/services/entities.py` `get_or_create_entity`: the insert runs in a SAVEPOINT, and on a unique violation it reuses the other request's row. Used by content extraction and political signals | `tests/test_entities.py` (forces the lost race on a real unique index) |
| 4 | An article created without text is stored as `full_text` | `ArticleCreate.content_availability` defaults to `full_text` and was stored as sent | `app/api/v1/endpoints/articles.py`: no text (empty or blank) → `headline_only` | `test_create_article_without_text_is_headline_only` |
| 5 | After a backend outage, "Last article collected" and "Automatic collection" stay on "could not be loaded" until a page reload (frontend) | Those two notes had no retry | `IngestionPanel.jsx`: a "Reload collection status" button while either failed | `Integration.test.jsx`: recovers after the backend comes back |
| 6 | Duplicate check note described the old candidate rule (frontend) | Text written for the old behaviour | `DuplicateCheckSection.jsx` note updated | (text only) |

Test-setup observation (not changed): Person A's `db_session` fixture does not roll back
rows that a test commits, so committed rows leak into later tests. The new entity tests
use their own names to avoid this.

## 10. Remaining known limitations

For Person A (backend design or accuracy; not changed in this run):

1. **SAME is rarely given.** SAME needs a headline cosine of ≥ 0.82 with shared entities;
   different publishers word one event very differently (the Hungary pair is about 0.30).
   This splits same-event coverage into separate events (stage 10, scenario A). Once two
   articles share an event, later runs label them SAME automatically, so the logic is circular.
2. **Stored `similarity_score` is not raw cosine.** It is a blend that first maps cosine
   from [-1, 1] to [0, 1], so unrelated headlines score about 0.48. The UI shows it as
   "Similarity 48%".
3. **No event-time extraction.** Event times are publication dates (`date`) or `unknown`;
   `event_time_disagreement` is never set.
4. **Entity aliases are never filled** (table exists, 0 rows, no route).
5. **Extraction quality:** wrong entity types, facts cut at decimal points, quote
   fragments without speakers, topics that are single words.
6. **AI detection flags from very short text** (article 66: 2 sentences, 94 characters).
   Tone (88%) and political "center" (90%) confidences are high even with no text.
7. **The scheduler only collects.** Embedding, matching, grouping and analysis do not run
   for new articles, and run counts reset when the backend restarts.
8. **URL normalization** keeps BBC `at_*` tracking parameters.
9. **Near-duplicate links are not followed to the first original:** a copy of a copy
   points to the copy (article 85 → 84 → 77).
10. **The Reuters feed URL returns 404.**
11. **The political-entity list misses some office-holders** (scenario E).
12. A database password appears to be written in
    `docs/daily-progress/2026-11-13-backend-infrastructure.md` on GitHub. Remove it, and change it
    if it is real (it stays in the git history).

Frontend (Person B):
- 7 React `act(...)` test warnings.
- The closed mobile menu's links can be reached with the keyboard.
- Back / Forward move between pages, not between views inside a page.
- Search and sort work on the newest 100 articles, and the match split on the 10 newest
  (no backend routes for these).
- No source status, no separate headline tone, no saved match reviews (no backend support).

## 11. Git commits

Recent commits on `main` (both contributors):

| Hash | Author | Date | Message |
| --- | --- | --- | --- |
| `34bfcb3` | sahitya0xsingh | 15 Nov | test(frontend): complete frontend integration testing |
| `e84a5d3` | sujanyd | 14 Nov | test(backend): complete backend integration and pipeline testing |
| `889fb03` | sujanyd | 13 Nov | feat(infrastructure): add postgres persistence and rss scheduler |
| `12e6595` | sahitya0xsingh | 13 Nov | feat(frontend): finalize infrastructure integration |
| `3f993bf` | sahitya0xsingh | 12 Nov | chore: integrate completed news intelligence features |
| `e2d6463` | sahitya0xsingh | 12 Nov | feat(frontend): complete news intelligence dashboard |
| `4760626` | sahitya0xsingh | 12 Nov | refactor(frontend): remove extra and outdated content from all pages |
| `e806900` | sahitya0xsingh | 12 Nov | feat(frontend): add newspaper-style design and print animations |
| `2cf4ca8` | sujanyd | 12 Nov | chore: integrate completed news intelligence features |
| `cd87631` | sujanyd | 12 Nov | feat(backend): complete news intelligence backend features |
| (this commit) | sahitya0xsingh | 15 Nov | test: verify complete news intelligence workflow |

In total, `main` has 28 commits by sujanyd and 31 by sahitya0xsingh before this commit.

This commit changes Person A's backend files (with the user's approval):
`alembic/env.py`, `app/api/v1/endpoints/articles.py`, `app/services/content_extraction.py`,
`app/services/duplicate_detection.py`, `app/services/political_signal.py`,
`app/services/entities.py` (new), and tests `tests/test_api_endpoints.py`,
`tests/test_comparison_and_reports.py`, `tests/test_entities.py` (new),
`tests/test_migrations.py` (new). Frontend: `IngestionPanel.jsx`,
`DuplicateCheckSection.jsx`, `Integration.test.jsx`.

## 12. Verified completion

Fixed checklist: the 48 application capabilities agreed on 12 November plus the
3 infrastructure items, so 51 in total. A database table alone, or a passing unit test
alone, was not counted. "Tested" means seen working end to end in this run.

| Status | Count | Capabilities |
| --- | --- | --- |
| Implemented and tested end to end | **47** | RSS ingestion; normalization; preprocessing; exact duplicates; near duplicates (after fix); Sentence Transformers; 384 dimensions; embedding storage; vector retrieval; similar articles; SAME / RELATED / DIFFERENT (accuracy limited); story grouping; topics; entities; facts; quotes; tone; headline framing; political signals; AI detection (backend, API, display, review warning, disclaimer); comparison; coverage differences; evidence; political comparisons; source references; report generation, listing, detail, navigation; the 11 frontend pages; PostgreSQL; persistent Qdrant; RSS scheduler |
| Implemented but not tested | 0 | — |
| Partially implemented | **3** | Event grouping (works, but same-event articles are split); event timeline (publication dates, not event times); event-time extraction and precision (no extraction) |
| Not implemented | **1** | Entity aliases |

- **Verified completion (implemented and tested): 47 / 51 = 92.2 %.**
- With partial counted as half: (47 + 1.5) / 51 = 95.1 %.

This is **not** 100 %: three capabilities are partial and one is missing. Several tested
capabilities also have the accuracy limits listed in section 10.
