# Frontend Test Report — 14 November 2026

Owner: Person B (frontend). Work was carried out on 15 November 2026 against
`main` at `e84a5d3`, which includes Person A's PostgreSQL / scheduler work
(`889fb03`) and backend testing (`e84a5d3`).

Every number below comes from a command that was actually run. The raw
outputs were the Vitest JSON report and the console logs of `vitest`, `oxlint` and `vite build`.

## 1. Total tests

Command: `npx vitest run` (Vitest 5.0.5, Node 26.8.2), the full frontend suite.

| Run | Test files | Tests | Passed | Failed | Skipped |
| --- | --- | --- | --- | --- | --- |
| Before any change (baseline, `main` at `e84a5d3`) | 22 | 383 | 379 | **4** | 0 |
| Final run (after the fixes below) | 23 | **405** | **405** | **0** | **0** |

Final run by file:

| File | Passed / total |
| --- | --- |
| AiDetection.test.jsx | 10 / 10 |
| App.test.jsx | 10 / 10 |
| ArticleDetails.test.jsx | 23 / 23 |
| ArticleInsights.test.jsx | 17 / 17 |
| ArticleMatching.test.jsx | 61 / 61 |
| Articles.test.jsx | 23 / 23 |
| Dashboard.test.jsx | 13 / 13 |
| FeatureCompletion.test.jsx | 10 / 10 |
| IngestionPanel.test.jsx | 3 / 3 |
| **Integration.test.jsx (new)** | 21 / 21 |
| Political.test.jsx | 20 / 20 |
| ReportsComparison.test.jsx | 26 / 26 (1 new) |
| SimilarArticles.test.jsx | 15 / 15 |
| Sources.test.jsx | 7 / 7 |
| StatusBadge.test.jsx | 5 / 5 |
| Stories.test.jsx | 12 / 12 |
| ToneFraming.test.jsx | 18 / 18 |
| VisualRefresh.test.jsx | 11 / 11 |
| client.test.js | 14 / 14 |
| coverage.test.js | 19 / 19 |
| newsApi.test.js | 25 / 25 |
| normalize.test.js | 22 / 22 |
| storiesApi.test.js | 20 / 20 |

The 22 new tests cover:
- the page address and Back / Forward;
- the scheduler status;
- the dashboard summary and its fallback;
- the duplicate check;
- the last collection time;
- choosing articles for a comparison.

No test was removed or skipped. The 4 baseline failures were fixed as described in section 6.

**Warnings (not failures):** React printed 7 "not wrapped in act(...)" warnings in 6 tests:
- 2 in ArticleMatching (`SideBySideComparison`);
- 1 in SimilarArticles;
- 2 in one Stories test;
- 2 in ReportsComparison, one of them in the new comparison test. That test is clean when run
  alone, so its warning depends on timing in the full run.

They do not change any result. The other 5 tests are older tests and were left as they are.

## 2. Production build and lint

| Command | Result |
| --- | --- |
| `npm run build` (`vite build`) | exit 0, 96 modules, `index.js` 425.27 kB (118.23 kB gzip), `index.css` 79.10 kB |
| `npm run lint` (`oxlint`) | exit 0, no warnings |

## 3. Environment used for the browser checks

- **Backend:** Person A's code at `e84a5d3`, unchanged, run locally with environment variables only.
- **Database:** PostgreSQL 16 in a local Docker container. The tables were created with
  `python -m app.db.init_db`, because `alembic upgrade head` fails (see section 8).
- **Embeddings:** `EMBEDDING_PROVIDER=sentence-transformers` (`all-MiniLM-L6-v2`, 384 dimensions).
- **Qdrant:** file storage (`QDRANT_URL=""`, `QDRANT_PATH` set to a local folder).
- **Scheduler:** on (`RSS_SCHEDULER_ENABLED=true`, every 60 minutes).
- **Frontend:** Vite dev server with `VITE_API_BASE_URL=http://127.0.0.1:8001`,
  `VITE_API_PREFIX=/api`, `VITE_USE_MOCK_DATA=false`.
- **Data:** only from the real pipeline.
  - The scheduler collected 83 articles from 4 feeds by itself.
  - Embeddings and pair matching were run through the API.
  - Story grouping and everything else were done through the UI.

## 4. API integration status

| Page / part | Endpoints seen in the browser | Result |
| --- | --- | --- |
| Dashboard | `/dashboard/summary`, `/sources`, `/articles?limit=5`, `/articles?limit=10` + `/articles/{id}/matches`, `/articles/ai-detection/flagged`, `/stories`, `/ingestion/scheduler/status`, `/articles?limit=100` | 36 requests, all HTTP 200; values matched the backend |
| Sources | `/sources`, `/ingestion/feeds`, `/articles?source_id=…`, `POST /sources` | OK |
| Articles | `/articles?limit&offset[&source_id]`, `/articles/{id}/matches` | OK |
| Article details | `/articles/{id}`, `/articles/{id}/extraction`, `/political-signals`, `/tone-framing`, `/similarity/article/{id}`, `/articles/{id}/matches`, `/ai-detection`, `POST /ai-detection/analyze`, `POST /detect-duplicates` | OK. One 500 from the backend: see section 8 |
| Stories / events | `/stories`, `/stories/{id}`, `/events/{id}`, `POST /stories/group/batch` | OK |
| Comparisons | `/comparisons`, `POST /comparisons`, `/comparisons/{id}` | OK |
| Reports | `/reports`, `POST /reports/generate`, `/reports/{id}` | OK |

The existing API tests check each request: endpoint, query parameters and method
(`newsApi.test.js`, `storiesApi.test.js`, `client.test.js`, `coverage.test.js`,
`Integration.test.jsx`). They also check that every reply is validated
(`normalize.test.js`) and that errors are shown (each page test).

New today: the frontend now uses Person A's new `GET /ingestion/scheduler/status`.
- The News Collection card shows "Automatic collection: On, every 60 minutes ·
  N automatic runs since the backend started · last run …, N new articles". It shows
  "Off" when the scheduler is disabled, and "Status could not be loaded" if the route is
  missing.
- The manual "Run News Collection" button (`POST /ingestion/run`) is unchanged.

## 5. Pages tested (browser, real backend)

| # | Page | What was done and seen |
| --- | --- | --- |
| 1 | Dashboard | All 7 totals matched `/dashboard/summary` (83 articles, 4 sources, …). The semantic engine line read `sentence-transformers · 384-dimensional embeddings`. The scheduler line showed the real automatic run (83 new articles). Recent articles (5), match split (69 pairs), flagged panel (0 flagged, with its explanation). No console errors on load. |
| 2 | News sources | Counts per source. Add-source form: an empty submit shows "Source name is required." and "Base URL is required."; `ftp://` shows "Base URL must start with http:// or https://"; a valid source was added. "View articles" opened Articles filtered to that source, with the empty state "No articles from this source yet". |
| 3 | Articles | Paging (6–10). Search "nvidia" found 7 matches. A–Z sort. "Full text" filter showed exactly the 4 full-text articles. "Not grouped yet" showed the empty state "No articles match these filters", and "Clear filters" reset all filters. |
| 4 | Article details | All 8 sections loaded for a full-text article: information, content, insights, political, tone, similar, AI detection and duplicate check. |
| 5 | Similar articles | Similarity and match confidence shown separately (for example 48% / 74%). "View article →" opened the similar article, and "← Back to …" returned. |
| 6 | Stories | "Group articles" went from "No stories yet" to the backend's result ("Grouped 83 articles: 47 new stories, 36 added to existing stories, 82 new events"). A 10-article story showed 2 publishers, 10 events and a 10-item publication timeline. |
| 7 | Events and timelines | Events from new stories showed the date with "Date only" precision. Events added to existing stories showed "Not known". This matches Person A's `story_grouping.py`. |
| 8 | Insights | Topics, entities, facts, quotes, tone and political signals were shown as sent. |
| 9 | AI detection | See section 5a. |
| 10 | News comparison | See section 5b. |
| 11 | Reports | See section 5b. |

Navigation: sidebar, deep links (`#/stories?name=story&storyId=27`,
`#/reports?reportId=1`), Back / Forward, and in-page back buttons all worked.

### 5a. AI detection UI

A full-text article showed:
- likelihood 24%, with the 75% review mark explained;
- "Not flagged for review";
- the backend's reading;
- confidence 65%, with what it is based on;
- the detector name and version, and the measures used;
- the disclaimer "A statistical estimate from sentence lengths and repeated words, not proof.
  It is not a judgement of the article or its publisher."

"Check again" called `POST /ai-detection/analyze` (200). The page never calls the estimate
proof.

The real data had no headline-only article, so "not enough text" could not be seen in the
browser. It is covered by the passing test `AiDetectionSection > says "not enough text"
instead of showing the backend default`, together with the error and invalid-reply tests.

### 5b. Comparison and report UI

- **Choosing articles:** in a 10-article story, ticking 4 articles changed the button to
  "Save the 4 chosen articles"; with 1 ticked it was disabled.
- **Saving:** the backend stored exactly the 4 ticked articles (IDs 35, 38, 55, 54, checked
  with `GET /comparisons/1`).
- **Comparison details:** the coverage and framing differences were shown (for example "BLAME 1 of
  4 articles (The Guardian)"). The supporting evidence showed the backend's quoted
  sentences per article, with links to the original articles.
- **HTML report:**
  - It was generated, opened at `#/reports?reportId=1`, and appeared in the report list.
  - "Download (HTML)" gave `report-1.html`, byte-for-byte the backend's stored `content`.
  - "Read article" opened the source article.

## 6. Bugs discovered and fixed

| # | Bug | Cause | Fix |
| --- | --- | --- | --- |
| 1 | `App.test.jsx` "navigates seamlessly across all views" failed | Since 13 November the open page is kept in the address, and jsdom keeps the address between tests, so a test could start on Articles | `tests/setup.js` resets the address to `/` after each test (the app behaviour is intended) |
| 2 | `App.test.jsx` "renders the metric cards" expected 4 "Needs the real backend" notes, got 5 | The "Flagged for review" card added on 12 November also needs the real backend | Expected count updated to 5, with the five cards named in the comment |
| 3, 4 | `Articles.test.jsx` (2 tests) looked for the old note text | The note under the filters was reworded on 12 November | Assertions updated to the current text; the behaviour checked (search over the newest 100, scoped to the source) is unchanged |
| 5 | Comparison button read "Save the 1 chosen articles as a comparison" | Missing case for fewer than 2 | Now reads "Choose at least 2 articles to save" (still disabled); new regression test |
| 6 | The frontend did not use the new scheduler status route | New backend route (`889fb03`) | Shown in the News Collection card. The "Last article collected" note no longer says the backend keeps no history |

## 7. Browser console errors

- **On loading every page: none.** Only Vite and React DevTools messages appeared.
- **One error during the comparison flow:** `GET /api/articles/35/extraction` was reported
  as "blocked by CORS policy". This was not a CORS problem: the backend log shows it answered
  **500** with `UniqueViolation: duplicate key value violates unique constraint
  "ix_entities_name" (Jensen Huang)`. A crashed request has no CORS headers, so the browser
  reports it as CORS. The same request returned 200 when repeated, and the page still
  loaded. See section 8, item 1.

## 8. Remaining issues

For Person A (backend, not changed):

1. **Concurrent extraction crashes (500).**
   - When two articles that mention the same new entity are analysed at the same time,
     both requests insert the entity and the second fails on `ix_entities_name`.
   - The comparison page loads analyses in parallel, so this can happen in normal use.
   - Fix idea: get-or-create with a retry on `IntegrityError`, or `INSERT ... ON CONFLICT DO NOTHING`.
2. **`alembic upgrade head` still fails on a new PostgreSQL database:**
   `value too long for type character varying(32)`. The revision id
   `0002_remaining_tables_and_constraints` is 37 characters. Stamping an existing
   database hides this; a fresh install fails.
3. The Reuters feed URL still returns 404.
4. The dashboard summary sends `qdrant_mode: ""` for file or server storage. The UI says
   "not reported by the backend".
5. The scheduler only collects. Embeddings, matching and grouping do not run after
   it, and its run counts reset when the backend restarts.
6. A database password appears to be written in
   `docs/daily-progress/2026-11-13-backend-infrastructure.md`. It should be removed, and
   changed if it is real.

For Person B (frontend):

- 7 React `act(...)` warnings in 6 tests (section 1), not failures.
- On phones, the closed menu drawer is off screen but its links can still be reached
  with the keyboard.
- Back / Forward work between pages, not between views inside a page.
- The limits listed on 12 November remain:
  - no source status;
  - headline tone is not measured separately;
  - the match split covers the 10 newest articles;
  - search and sort work on the newest 100 articles;
  - match reviews cannot be saved.

Layout: at 375 px in dark and light mode, no page scrolled sideways (page width 375 on
all 8 pages checked). The browser pane was hidden during this run, so the page-turn
animation stayed on its first frame. The final layout after the animation was seen on
13 November.

## 9. Files changed

- `frontend/src/api/newsApi.js`, `frontend/src/api/normalize.js`: scheduler status.
- `frontend/src/components/IngestionPanel.jsx`: automatic collection line.
- `frontend/src/components/StoryComparison.jsx`: button text for fewer than 2 articles.
- `frontend/src/tests/setup.js`, `App.test.jsx`, `Articles.test.jsx`: test fixes (section 6).
- `frontend/src/tests/Integration.test.jsx` (new, 21 tests), `ReportsComparison.test.jsx` (1 new test).
- This report.
