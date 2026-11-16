# Parallax — Backend Improvement Milestone Report
**Date**: 16 November 2026  
**Project**: Parallax — Multi-Source News Intelligence System  
**Status**: Completed and Fully Verified  

---

## 1. Executive Summary

This milestone addressed and resolved the five key backend improvement areas identified in the 15 November project audit without rebuilding the existing application. All improvements preserve established architectural patterns, protect working integrations, and enhance system security, data accuracy, and relational consistency.

### Key Achievements
- **Database Credential Security**: Remediated the exposed database password in `docs/daily-progress/2026-11-13-backend-infrastructure.md`. Replaced it with a safe placeholder (`<DB_PASSWORD>`). Validated that `.gitignore` excludes `.env` and that `.env.example` contains only non-sensitive templates. Verified zero remaining exposed password strings across the repository.
- **Event-Time Extraction**: Created `app/services/event_time.py` providing explicit date/time extraction (ISO, Month-Day-Year, Day-Month-Year) and relative date resolution ("yesterday", "last Monday", "two days ago", "earlier this week") anchored to article publication time. Strictly separated `published_at`, `retrieved_at`, and `event_time`, while tracking precision (`exact`, `date`, `range`, `unknown`) and cross-source timeline disagreement.
- **Event Grouping Accuracy**: Enhanced `app/services/matching.py` and `app/services/story_grouping.py` with multi-signal decision processes. Evaluates headline and body semantics, canonical entity overlap, event-time compatibility, and publication time gaps. Prevents accidental merges of distinct occurrences involving the same public figures while correctly clustering same-event coverage across publishers.
- **Entity Alias Resolution**: Built `app/services/entities.py` featuring `EntityAliasService` with canonical entity mappings (e.g. `RBI` $\rightarrow$ `Reserve Bank of India`, `PM Modi` $\rightarrow$ `Narendra Modi`, `U.S.` $\rightarrow$ `United States`), case-insensitive alias lookups, context-aware resolution (e.g. disambiguating `Supreme Court` to `Supreme Court of India` vs `Supreme Court of the United States`), and concurrent duplicate prevention via nested transaction SAVEPOINTs.
- **Extraction Quality**: Upgraded sentence splitting in `app/services/content_extraction.py` to prevent sentence truncation on abbreviations (`U.S.`, `Mr.`, `Dr.`) and decimal numbers (`2.8%`). Refined quotation parsing to handle multiline quotes up to 2000 characters and attributed speakers with titles without trailing phrase leakage. Integrated canonical alias resolution into article content extraction.
- **Test Verification**:
  - New targeted test suite: `tests/test_parallax_improvements.py` (**22 passed, 0 failed** in 3.69s).
  - Complete backend test suite: **249 passed, 0 failed** in 20.07s.
  - Complete frontend test suite: **406 passed, 0 failed** in 1.84s across 23 test files.

---

## 2. Before-and-After Analysis

| Area | Before | After |
|---|---|---|
| **1. Database Credential Security** | Real password string recorded in `docs/daily-progress/2026-11-13-backend-infrastructure.md`. | Password sanitized and replaced with `<DB_PASSWORD>`. `.gitignore` excludes `.env`. Automated scanning tests verify zero exposed credentials in documentation. |
| **2. Event-Time Extraction** | Articles assumed publication date as event date or left event time unassigned. | Content parsed for explicit dates and relative terms ("yesterday", "last Monday"). `published_at` used only as reference anchor. Precision (`exact`, `date`, `range`, `unknown`) and conflict disagreement flags stored. |
| **3. Event Grouping Accuracy** | Pure threshold matching frequently caused false positives for same-actor different-date stories or false negatives for varied headline phrasing. | Multi-signal evaluation: combines headline embeddings, body semantics, canonical entity overlap, event-time delta, and publication recency. Distinguishes separate events involving the same person while grouping multi-publisher coverage of the same event. |
| **4. Entity Alias Resolution** | Mention variants (`RBI`, `Reserve Bank of India`, `PM Modi`, `Narendra Modi`) were stored as separate disconnected entities. | `EntityAliasService` maps variants to canonical records. Contextual disambiguation resolves ambiguous names (`Supreme Court`). Duplicate creation prevented via nested transaction SAVEPOINTs. |
| **5. Extraction Quality** | Sentence splitter broke on `U.S.` or `2.8%`. Quotes over 400 chars clipped. Speaker attribution captured trailing text like `at the press conference`. | Splitter protects common abbreviations and decimals. Quotes capture up to 2000 chars. Attribution cleanly isolates speaker name and title. Extracted entities automatically link to canonical records. |

---

## 3. Implementation Details

### Phase 1: Database Credential Security
- **File Modified**: `docs/daily-progress/2026-11-13-backend-infrastructure.md`
- **Action**: Identified the database password string and replaced it with `<DB_PASSWORD>`. Verified that `.env` is ignored by Git, `.env.example` contains only generic template values, and automated git grep regression tests assert the string is absent from documentation.

### Phase 2: Event-Time Extraction (`app/services/event_time.py`)
- Implemented `EventTimeExtractionService` with regex and rule-based parsing:
  - Explicit ISO timestamps: `YYYY-MM-DD` and `YYYY-MM-DD HH:MM:SS UTC` $\rightarrow$ `exact` or `date` precision.
  - Formatted text dates: `October 24, 2026` / `24 October 2026` with optional 12-hour/24-hour time.
  - Relative temporal terms: `yesterday`, `today`, `two days ago`, `48 hours ago`, `last Monday`, `on Tuesday`, `earlier this week`, `over the weekend`.
  - Preserves original raw text and character offsets as evidence.
  - Reconciles multiple extracted dates across articles and flags `event_time_disagreement` when dates diverge by $> 24$ hours.

### Phase 3: Event Grouping Improvement (`app/services/matching.py`, `app/services/story_grouping.py`)
- Updated pairwise matching logic:
  - Extracts and compares event times between article candidates.
  - Introduces balanced multi-signal `SAME` classification when headline similarity $\ge 0.72$, body similarity $\ge 0.68$, shared entity count $\ge 2$, and event times are aligned without conflict.
  - Prevents false-positive `RELATED` classifications for articles sharing a prominent person or entity but occurring weeks apart with weak semantic similarity ($< 0.40$), categorizing them as `DIFFERENT`.
  - Updated `StoryEventGroupingService` to extract event times during grouping and propagate conflict flags to the parent `Event`.

### Phase 4: Entity Alias Resolution (`app/services/entities.py`)
- Created `EntityAliasService` with support for:
  - Canonical entity dictionary: `Reserve Bank of India` (`RBI`), `Narendra Modi` (`PM Modi`), `United States` (`U.S.`, `USA`), `Federal Reserve` (`Fed`), `European Central Bank` (`ECB`), `United Nations` (`UN`), `Jerome Powell` (`Chair Powell`).
  - Contextual resolution: Resolves `Supreme Court` to `Supreme Court of India` when context references Indian geography/institutions, or to `Supreme Court of the United States` when American context is present.
  - Thread-safe, concurrency-safe get-or-create using `db.begin_nested()` SAVEPOINTs.
  - Backward compatibility: Preserves `find_entity()` and `get_or_create_entity()` signatures.

### Phase 5: Extraction Quality Improvement (`app/services/content_extraction.py`)
- Enhanced `split_sentences()`:
  - Uses boundary regex to detect sentence terminators while protecting common journalistic abbreviations (`mr.`, `dr.`, `u.s.`, `u.k.`, `u.n.`, `gen.`, `sen.`, `dept.`, `inc.`, `corp.`, `e.g.`, `i.e.`) and numbers with decimals (`2.8%`).
- Enhanced `extract_quotes()`:
  - Extended quote length buffer from 400 to 2000 characters.
  - Improved attribution regex: strips honorifics (`Dr.`, `Mr.`, `President`) from the speaker's name, records the honorific in `speaker_title`, and terminates name capture before prepositional phrases (`at the press conference`).
- Enhanced `extract_and_store_article_content()`:
  - Integrates `EntityAliasService.resolve_entity()` so that extracted mentions (`RBI`, `U.S.`, `PM Modi`) link to unified canonical entity records while accumulating mention counts and salience scores.

---

## 4. Test Results and Regression Suite

### Targeted Milestone Tests (`tests/test_parallax_improvements.py`)
- **22 test cases**, 100% passing:
  - `TestEventTimeExtraction` (9 tests): Explicit ISO, MDY, relative yesterday, relative two days ago, relative weekday, range earlier this week, missing date unknown, reconciliation disagreement, publication vs event date separation.
  - `TestEventGroupingAccuracy` (3 tests): Same event across different publishers, same person involved in different events weeks apart, unrelated events remaining different.
  - `TestEntityAliasResolution` (5 tests): RBI $\rightarrow$ Reserve Bank of India, PM Modi $\rightarrow$ Narendra Modi, U.S. $\rightarrow$ United States, Supreme Court contextual resolution, duplicate prevention on repeated calls.
  - `TestExtractionQuality` (4 tests): Sentence splitting without breaking on abbreviations/decimals, complete fact preservation with evidence, multiline quote preservation with clean speaker attribution, accurate entity type categorization.
  - `TestSecurityRemediation` (1 test): Documentation secret scanning regression test.

### Full Test Suites
- **Backend (pytest)**: **249 passed, 0 failed** in 20.07s across 17 test modules.
- **Frontend (vitest)**: **406 passed, 0 failed** in 1.84s across 23 test files.

---

## 5. Files Modified and Added

| File | Change Type | Description |
|---|---|---|
| `docs/daily-progress/2026-11-13-backend-infrastructure.md` | Modified | Sanitized exposed database connection string. |
| `app/services/event_time.py` | Added | Event-time extraction and reconciliation service. |
| `app/services/entities.py` | Modified | Canonical entity and alias resolution service with contextual logic. |
| `app/services/matching.py` | Modified | Multi-signal matching with event-time deltas and actor disambiguation. |
| `app/services/story_grouping.py` | Modified | Event grouping with event-time extraction and conflict detection. |
| `app/services/content_extraction.py` | Modified | Sentence splitting, quote parsing, and canonical alias integration. |
| `tests/test_parallax_improvements.py` | Added | 22 comprehensive regression tests for all 5 improvement areas. |
| `docs/daily-progress/2026-11-16-backend-improvements.md` | Added | Milestone documentation and verification report. |

---

## 6. Completion Audit Checklist

| Improvement Area | Status | Verification Summary |
|---|:---:|---|
| **1. Database Credential Security** | **Tested and Verified** | Secret sanitized in docs, `.gitignore` validated, zero exposed credentials, automated scan test passing. |
| **2. Event-Time Extraction** | **Tested and Verified** | Explicit and relative dates extracted, anchored to publication date, precision and conflict flags recorded. |
| **3. Event Grouping Accuracy** | **Tested and Verified** | Multi-signal evaluation separates distinct occurrences involving same entities while grouping cross-publisher event coverage. |
| **4. Entity Alias Resolution** | **Tested and Verified** | Canonical entities, aliases, context-dependent resolution, and SAVEPOINT duplicate prevention fully operational. |
| **5. Extraction Quality** | **Tested and Verified** | Clean sentence splitting, full fact preservation, multiline quotes without clipping, clean speaker extraction. |

All five problem areas have been addressed, implemented, and thoroughly tested with zero regressions.
