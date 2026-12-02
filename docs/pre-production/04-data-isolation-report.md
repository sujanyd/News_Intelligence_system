# 04 — Multi-User Data Isolation Report

**Test Suite:** `tests/test_preproduction_security_and_isolation.py::TestMultiUserDataIsolation`  
**Result:** **PASS (Zero Cross-User Data Leaks)**

## 1. Test Environment & Actors
- Isolated SQLite test DB with foreign key enforcement (`PRAGMA foreign_keys=ON`) and `strict_client` (zero auth overrides).
- Actors created independently:
  - **User A** (`user_a@example.com`, role `USER`)
  - **User B** (`user_b@example.com`, role `USER`)
  - **Admin** (`iso_admin@parallax.news`, role `ADMIN`)

## 2. Isolation Matrix Verified

| Resource | Attack Vector Tested | Expected | Actual | Status |
| --- | --- | --- | --- | --- |
| Bookmarks (`GET /workspace/bookmarks`) | User B lists bookmarks after User A saves an article | Empty `[]` | `[]` | **PASS** |
| Collections list (`GET /workspace/collections`) | User B lists collections after User A creates one | Empty `[]` | `[]` | **PASS** |
| Collection detail (`GET /workspace/collections/{col_id}`) | User B fetches User A's collection ID directly via URL | `404` | `404` | **PASS** |
| Collection edit (`PUT /workspace/collections/{col_id}`) | User B attempts to rename User A's collection | `404` | `404` | **PASS** |
| Collection delete (`DELETE /workspace/collections/{col_id}`) | User B attempts to delete User A's collection | `404` | `404` | **PASS** |
| Collection articles (`POST/DELETE /collections/{col_id}/articles`) | User B attempts to add/remove articles in User A's collection | `404` | `404` | **PASS** |
| Private notes (`GET /workspace/notes`, `/notes/article/{id}`) | User B reads User A's private notes | Empty `[]` | `[]` | **PASS** |
| Private notes (`PUT/DELETE /workspace/notes/{note_id}`) | User B edits or deletes User A's private note ID | `404` | `404` | **PASS** |
| Admin privacy boundary (`GET /workspace/notes*`) | Admin attempts to read User A's private notes | Empty `[]` | `[]` | **PASS** |
| Feedback (`GET /workspace/feedback/my`) | User B reads User A's submitted feedback | Empty `[]` | `[]` | **PASS** |
| Personal data export (`GET /workspace/export`) | User B exports data; User A exports data checked for `password_hash`/`mfa_secret` | Isolated own data, zero secrets | Verified | **PASS** |
| Account deletion (`DELETE /workspace/account`) | User A deletes own account; verify User B remains unaffected | User A `401`, User B `200` | Verified | **PASS** |

## 3. Defect Caught & Remediated During Isolation Testing
- **DEF-18 (P1):** `workspace.py` referenced `article.publisher` instead of `article.source.name`, causing HTTP 500 `AttributeError` when creating/listing bookmarks or viewing collection details. Fixed cleanly via `_article_publisher_name(article)` and verified by full regression & isolation test runs.
