# Parallax Error Monitoring — Frontend Summary (Person B)

One commit on `main` with only the frontend work. It needs Person A's backend
(`feature/error-monitoring-backend`) merged before the Error Monitoring tab shows data.
Until then the tab shows an error message, error reports are dropped quietly, and the rest
of the site works as before.

## What it does

- **Catches errors.** It catches page and app crashes (Error Boundaries), uncaught errors,
  unhandled promise rejections, and API failures (network, timeout, 5xx, invalid JSON). It
  sends them to `POST /api/v1/telemetry/frontend-errors`. Secrets, emails and form data are
  removed first. Repeats are limited, and it never reports its own failures.
- **Safe fallback.** The user sees a plain message, an error reference they can copy
  (`ERR-…`, the same ID stored by the backend), and Try again and Go to the Dashboard
  buttons. No stack trace is shown.
- **Admin Portal → Error Monitoring tab.** It has:
  - overview cards;
  - an errors-over-time chart;
  - severity, status and service breakdowns;
  - top and recent issues;
  - a searchable, filtered, paginated issue table;
  - an issue details panel with copy buttons;
  - the status workflow, notes and resolution history;
  - occurrence history with lookup by request ID;
  - JSON and Markdown export;
  - auto-refresh that pauses while the tab is hidden.

  401 and 403 have their own clear screens. Everything shown is real backend data.

## Results

| Check | Result |
| --- | --- |
| Tests | 27 files, **475 passed** (422 on `main` before + 53 new), 0 failed |
| Lint (oxlint) | 0 errors. The same 4 warnings as `main`, none in new code. |
| Build | OK. Main JS 486.98 kB. The Error Monitoring panel loads separately (36.22 kB). |
| Live check with Person A's backend (separate local DB) | Telemetry, dashboard, status change, notes, request-ID lookup and both exports all worked. The planted password was stored as `[REDACTED]`. No sideways scrolling at 390 px. |

Screenshots: `frontend/docs/error-monitoring/screenshots/` (7 files).

## Needs Person A

1. Admin error endpoints don't require MFA when the admin never turned MFA on
   (`app/api/deps.py:173`).
2. `GET /admin/errors/issues` has no date filter (the UI filters the loaded page only).
3. There is no per-request error rate (the UI shows occurrences per hour).
4. Export accepts only status, severity, service, issue_id and limit.
5. Optional: add `expose_headers=["X-Request-ID"]` to CORS.

Full details: `PARALLAX_ERROR_MONITORING_FRONTEND_REPORT.md`.
