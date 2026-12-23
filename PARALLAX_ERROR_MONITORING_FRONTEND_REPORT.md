# Parallax Error Monitoring — Frontend Report (Person B)

Delivered as one commit on `main`. It contains only the frontend work and none of Person A's
backend commits. The same work, built on Person A's branch, is also on
`feature/error-monitoring-frontend`.

**Until Person A's backend (`feature/error-monitoring-backend`) is merged into `main`:**
- The telemetry and `/api/v1/admin/errors/*` routes don't exist on `main`. Error reports are
  dropped quietly, without retries or loops.
- The Error Monitoring tab shows a plain error message, not data.

Nothing else on the site changes. `main`'s backend already allows the `X-Request-ID` header
that the frontend now sends.

The frontend follows `docs/error-monitoring/API_CONTRACT.md` (on Person A's branch). No
backend, migration or environment file was changed.

## 1. What was built

### Error collection (Task 2)

| Source | How it is caught | `error_code` sent |
| --- | --- | --- |
| A page crashes while rendering | Page `ErrorBoundary` around each tab (`App.jsx`) | `REACT_RENDER_ERROR` |
| The whole app crashes | App-level `ErrorBoundary` in `main.jsx` | `REACT_RENDER_ERROR` |
| Uncaught runtime error | `window` `error` listener | `JS_RUNTIME_ERROR` |
| Rejected promise nobody handled | `window` `unhandledrejection` listener | `UNHANDLED_REJECTION` |
| API failure (network, timeout, 5xx, invalid JSON) | `api/client.js` and `api/errorMonitoringApi.js` | `API_UNREACHABLE`, `API_TIMEOUT`, `API_HTTP_5xx`, `API_INVALID_JSON` |

Each report goes to `POST /api/v1/telemetry/frontend-errors`. It contains only the fields
in the contract: message, stack, component, route, release, HTTP status, endpoint, request
ID and timestamp. The payload stays under 15 000 bytes (the backend limit is 16 KB).

Safety rules in `monitoring/errorReporter.js`:

- **Sanitizing.** Before anything is sent, the reporter removes JWTs, `Bearer`/`Basic`
  values, password/token/secret/api_key/cookie/csrf/otp/code values, email addresses and
  passwords inside URLs. It never reads form fields, notes or storage. It also strips the
  query string from the route.
- **No loops.** Requests to `/telemetry/` are never reported. A guard stops a report from
  being sent while another one is in progress.
- **No floods.** The same error is sent at most once per 60 seconds, and the reporter sends
  at most 10 reports per minute.
- **Isolated sending.** Reports go by plain `fetch` with `credentials: 'omit'` and
  `keepalive`, so the user's login cookie and token are never attached.
- **Turned off in tests, in mock mode, and when no API URL is configured.**
- 4xx responses (wrong password, 404, 403) are normal answers, so they are not reported.

**Request IDs.** Every API request now sends an `X-Request-ID` header (`web-XXXXXXXXXXXX`).
The backend's CORS setup does not expose its own response header to the browser, so the
frontend uses the ID it generated itself. The backend keeps any valid ID it receives, so
the same ID appears in both the browser and the backend logs. This was confirmed live.

### Safe fallback (Task 3)

`components/ErrorFallback.jsx` shows:

- a plain message;
- the **error reference** (`ERR-XXXXXXXXXXXX`, the same value saved as the backend
  request ID), with a **Copy reference** button;
- **Try again** and **Go to the Dashboard** buttons.

It shows at most a 200-character sanitized summary. It never shows a stack trace or any
backend detail.

### Admin Portal → Error Monitoring (Tasks 4–12)

The new **Error Monitoring** tab in `pages/AdminPortal.jsx` is lazy-loaded, so ordinary
visitors don't download it.

| Part | File | Backend endpoint |
| --- | --- | --- |
| Time window (24 h / 7 d / 30 d), auto-refresh (15 s / 30 s / 60 s / off), Refresh now | `ErrorMonitoringPanel.jsx` | — |
| 7 overview cards: total occurrences, unique issues, critical, unresolved, resolved, most affected service, error rate | `ErrorMonitoringPanel.jsx` | `summary`, `services` |
| Monitoring health line | `ErrorMonitoringPanel.jsx` | `health` |
| Errors over time (stacked by severity, with a "Show as a table" fallback) | `ErrorCharts.jsx` | `trends` |
| Severity and status distribution, errors by service | `ErrorCharts.jsx` | `summary`, `services` |
| Most frequent and most recent issues | `ErrorCharts.jsx` | `summary`, `issues?limit=5` |
| Issue table: search, severity, service, status, release, last-seen dates, sort, pagination (20 per page) | `ErrorIssueTable.jsx` | `issues` |
| JSON and Markdown export | `ErrorIssueTable.jsx`, `ErrorIssueDetails.jsx` | `export` |
| Details: facts, related request or job, sanitized stack trace, copy buttons | `ErrorIssueDetails.jsx` | `issues/{id}` |
| Status workflow (open → acknowledged → investigating → resolved / ignored / reopened), with an optional note | `ErrorIssueDetails.jsx` | `PATCH issues/{id}/status` |
| Investigation notes and resolution history | `ErrorIssueDetails.jsx` | `POST issues/{id}/notes`, `issues/{id}` |
| Occurrence history (10 per page) and lookup by request ID | `ErrorIssueDetails.jsx` | `issues/{id}/occurrences` |

How it behaves:

- **Polling** (`monitoring/usePolling.js`) pauses while the browser tab is hidden and
  refreshes when the tab becomes visible again. After a failure it waits twice as long
  before trying again, up to 5 minutes. It stops on 401/403 or when the panel closes.
- **Login and permission problems.** 401 shows "Please sign in again." 403 shows "Not
  allowed." Both offer Sign in and Try again buttons, and polling stops. If the backend is
  down, a warning appears and the last data stays on screen.
- **Data.** Everything shown comes from the real backend. If a call fails, the panel shows
  an empty or error state, never invented numbers. Test fixtures exist only inside the two
  test files.
- **Safe display.** Text from the backend is rendered as plain text through React, never as
  HTML. Live check: a note containing `<b>bold?</b>` showed as the literal text "bold?"
  with no `<b>` element.
- **Accessibility.** Every control has a label. The chart has `role="img"`, an
  `aria-label` summary and a table version. Status changes are announced. The table has a
  caption.
- **Layout.** The CSS (`styles/monitoring.css`) uses the existing theme variables, so the
  newsprint and night editions both work. It switches to one column below 900 px and below
  520 px.

## 2. Files changed

All files are under `frontend/`. No file outside `frontend/` was changed, apart from these
two report files.

| File | Change |
| --- | --- |
| `src/monitoring/errorReporter.js` | new, +444 |
| `src/monitoring/usePolling.js` | new, +77 |
| `src/monitoring/errorMonitoringHelpers.js` | new, +123 |
| `src/api/errorMonitoringApi.js` | new, +212 |
| `src/api/client.js` | +40 −8 (request ID header, `ApiError` keeps status, request ID and endpoint, failures reported) |
| `src/components/ErrorBoundary.jsx` | +29 −27 (reports the crash, shows `ErrorFallback`) |
| `src/components/ErrorFallback.jsx` | new, +68 |
| `src/components/CopyButton.jsx` | new, +39 |
| `src/components/errorMonitoring/ErrorMonitoringPanel.jsx` | new, +341 |
| `src/components/errorMonitoring/ErrorCharts.jsx` | new, +185 |
| `src/components/errorMonitoring/ErrorIssueTable.jsx` | new, +318 |
| `src/components/errorMonitoring/ErrorIssueDetails.jsx` | new, +415 |
| `src/styles/monitoring.css` | new, +425 |
| `src/pages/AdminPortal.jsx` | +16 −2 (Error Monitoring tab, lazy-loaded) |
| `src/App.jsx` | +2 −1 (named page boundary, CSS import) |
| `src/main.jsx` | +20 −1 (global listeners, app-level boundary) |
| `src/tests/ErrorReporting.test.jsx` | new, 20 tests |
| `src/tests/ErrorMonitoring.test.jsx` | new, 33 tests |
| `docs/error-monitoring/screenshots/*.png` | 7 screenshots |

Routes: no new URL. The section lives inside the existing `#/admin` page as the
**Error Monitoring** tab.

## 3. Verification (actual results)

### Automated (run on `main` plus this commit, 23 Dec 2026)

| Check | Before (plain `main`) | After |
| --- | --- | --- |
| `npx vitest run` | 25 files, 422 tests passed | **27 files, 475 tests passed**, 0 failed |
| `npx oxlint` | 0 errors, 4 warnings | **0 errors, the same 4 warnings** (all in files that already had them; none in new code) |
| `npx vite build` | OK | **OK**, main JS 486.98 kB (gzip 133.78 kB), separate `ErrorMonitoringPanel` chunk 36.22 kB, no size warning |

"Before" is plain `main`. On Person A's branch the same work gave 480 passed (427 + 53).

The 53 new tests cover these areas:

- sanitizing (JWT, Bearer, password, email, URL password);
- the payload contract and size limit;
- stack parsing;
- reporting being off by default;
- de-duplication, the 10-per-minute limit and the recursion guard;
- skipping `/telemetry/` requests;
- the global listeners;
- ErrorBoundary report, reference ID and copy;
- the request ID header;
- 500 reported but 404 not reported;
- every admin endpoint and its query string;
- 401 and 403 screens;
- the backend-down warning;
- overview numbers;
- filters, search, sort and pagination;
- details, status change, notes and the occurrence lookup;
- exports;
- polling (pausing while hidden, backoff, stopping);
- labels and the chart's text version;
- note text never rendered as HTML;
- the responsive CSS rules.

### Live check against Person A's real backend

Setup (this needs Person A's backend, so it ran on their branch):

- Person A's backend at `6493be8`, run locally on port 8002.
- A **separate** PostgreSQL database (`error_monitoring_e2e`) in the local Docker
  container, migrated to `0006_error_monitoring_tables`. The demo database was not
  touched.
- A local test admin created with `scripts/bootstrap_admin.py`.
- The frontend run with Vite on port 5175.

| Step | Result |
| --- | --- |
| Telemetry endpoint, CORS and request ID echo | `202 Accepted`. The backend returned the same `X-Request-ID` the client sent. |
| Uncaught runtime error in the browser | Reported, `202`. Shown as `JS_RUNTIME_ERROR`. The planted `password=hunter2` was stored as `password=[REDACTED]`. |
| Unhandled promise rejection | Reported, `202`. Shown as `UNHANDLED_REJECTION`. |
| Overview cards, charts, health line | Real numbers: 3 occurrences, 3 issues, Frontend most affected, health "MONITORING HEALTHY", release 0.1.0. |
| Issue table and details | All 3 issues listed. Details show the fingerprint, stack, route and request ID `ERR-…`, the same reference the fallback would show. |
| Status change → Investigating with a note | "Status changed to Investigating." The change appears in the resolution history. |
| Add investigation note | "Note added." The note appears with the admin and the time. HTML in the note shows as plain text. |
| Find occurrence by request ID | The existing ID finds the occurrence. An unknown ID shows "No occurrence has request ID …". |
| Export JSON / Markdown | Downloaded `parallax-errors-export.json` (4 808 bytes) and `parallax-errors-export.md` (2 325 bytes). Both contain `[REDACTED]`, and neither contains the planted password. |
| Phone width (390 px) | No sideways scrolling on the overview or the details (`scrollWidth` 390 = viewport 390). |

The live check found one layout bug, which is now fixed: the long name in "Most affected
service" overflowed its card on desktop.

### Screenshots

Taken from the live local stack. The topbar is unpinned in the element shots so it does not
cover them.

- `frontend/docs/error-monitoring/screenshots/01-overview-desktop.png`
- `frontend/docs/error-monitoring/screenshots/02-charts-desktop.png`
- `frontend/docs/error-monitoring/screenshots/03-issue-table-desktop.png`
- `frontend/docs/error-monitoring/screenshots/04-issue-details-desktop.png`
- `frontend/docs/error-monitoring/screenshots/05-overview-dark.png`
- `frontend/docs/error-monitoring/screenshots/06-overview-phone.png`
- `frontend/docs/error-monitoring/screenshots/07-issue-details-phone.png`

Not checked live: the fallback screen after a real render crash. It is covered by the
ErrorBoundary tests only.

## 4. Remaining blockers and notes for Person A

1. **MFA is not enforced for admins who never turned it on.** `app/api/deps.py:173` checks
   MFA only when `mfa_enabled` is true. A local admin without MFA opened every
   `/api/v1/admin/errors/*` endpoint. The contract says these endpoints need an admin
   *with* verified MFA. This needs a backend decision. The frontend already handles the
   403 if the backend starts refusing.
2. **No date filter on `GET /admin/errors/issues`.** The "Last seen from/to" fields filter
   only the page already loaded. The UI says so.
3. **No per-request error rate.** The "Error rate" card shows occurrences per hour and says
   so on the card.
4. **Export ignores search, release and date.** The backend export accepts only status,
   severity, service, issue_id and limit. The UI states this under the buttons.
5. **CORS does not expose `X-Request-ID`.** Suggest adding
   `expose_headers=["X-Request-ID"]` in `app/main.py`. The frontend works without it
   because it generates the ID itself.
6. **Test email domains.** The login endpoint rejects reserved test domains such as
   `.test` with a 422. Use an `example.com` address for local admins.
7. Person A's 4 live-PostgreSQL backend tests were skipped on their side. They were not run
   here either.

## 5. Not done, by design

- No deploy. Production needs Person A's backend merged first, including migrations 0005 and 0006.
- No backend, migration or environment file changes.
