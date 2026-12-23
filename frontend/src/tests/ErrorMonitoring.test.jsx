import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, act, renderHook } from '@testing-library/react'
import React from 'react'
import { AuthProvider, useAuth } from '../context/AuthContext'
import AdminPortal from '../pages/AdminPortal'
import ErrorMonitoringPanel from '../components/errorMonitoring/ErrorMonitoringPanel'
import { createErrorMonitoringApi, toQueryString } from '../api/errorMonitoringApi'
import {
  buildDiagnosticSummary,
  computeOverview,
  filterByLastSeen,
  findRelatedRecords,
} from '../monitoring/errorMonitoringHelpers'
import { nextPollDelay, usePolling, MAX_POLL_DELAY_MS } from '../monitoring/usePolling'
import { saveTextFile } from '../utils/download'
import { readFileSync } from 'node:fs'

// Downloads cannot happen in the test browser: record them instead
vi.mock('../utils/download', () => ({ saveTextFile: vi.fn(), REPORT_FILE_TYPES: {} }))

// ---------------------------------------------------------------------------
// Test-only fixtures shaped exactly like docs/error-monitoring/API_CONTRACT.md.
// They exist only inside this test file and never ship in the app.
// ---------------------------------------------------------------------------

const XSS_TITLE = '<img src=x onerror="window.__xssRan=true"> Feed failed'
const XSS_STACK = 'Traceback (most recent call last):\n  File "app/services/rss_ingestion.py", line 355\n<script>window.__xssRan=true</script>'

const SUMMARY = {
  window_hours: 24,
  total_issues: 18,
  open_issues: 7,
  reopened_issues: 2,
  resolved_issues: 8,
  ignored_issues: 1,
  critical_open_issues: 2,
  occurrences_in_window: 143,
  affected_services_count: 5,
  severity_breakdown: { critical: 2, error: 11, warning: 5, info: 0, debug: 0 },
  status_breakdown: { open: 7, acknowledged: 0, investigating: 0, resolved: 8, ignored: 1, reopened: 2 },
  top_issues: [
    {
      id: 12,
      fingerprint: '9f2a',
      service: 'rss_ingestion',
      severity: 'error',
      status: 'open',
      error_code: 'RSS_HTTP_404',
      exception_type: 'RuntimeError',
      title: 'HTTP error 404: Permanent error, not retrying',
      occurrence_count: 48,
      first_seen_at: '2026-12-22T08:00:00Z',
      last_seen_at: '2026-12-23T03:00:00Z',
    },
  ],
}

const SERVICES = {
  window_hours: 24,
  services: [
    { service: 'api', total_issues: 3, open_issues: 1, critical_open_issues: 0, occurrences_in_window: 20, last_error_at: '2026-12-23T02:00:00Z' },
    { service: 'rss_ingestion', total_issues: 4, open_issues: 2, critical_open_issues: 1, occurrences_in_window: 32, last_error_at: '2026-12-23T03:00:00Z' },
  ],
}

const TRENDS = {
  window_hours: 24,
  bucket: 'hour',
  service: null,
  severity: null,
  points: [
    { bucket_start: '2026-12-23T01:00:00Z', total: 14, critical: 1, error: 10, warning: 3 },
    { bucket_start: '2026-12-23T02:00:00Z', total: 6, critical: 0, error: 4, warning: 2 },
  ],
}

function makeIssue(id, extra = {}) {
  return {
    id,
    fingerprint: `fp${id}`,
    service: 'rss_ingestion',
    severity: 'error',
    status: 'open',
    error_code: 'RSS_FETCH_ERROR',
    exception_type: 'RuntimeError',
    title: `Issue number ${id}`,
    sanitized_message: `Issue number ${id}`,
    source_file: 'app/services/rss_ingestion.py',
    function_name: 'fetch_and_parse_feed',
    line_number: 355,
    release: '0.1.0',
    environment: 'production',
    occurrence_count: 48,
    reopened_count: 0,
    first_seen_at: '2026-12-22T08:00:00Z',
    last_seen_at: '2026-12-23T03:00:00Z',
    resolved_at: null,
    last_request_id: `req-${id}`,
    ...extra,
  }
}

const ISSUE_LIST = {
  total: 42,
  skip: 0,
  limit: 20,
  items: [makeIssue(12, { title: XSS_TITLE, sanitized_message: XSS_TITLE }), makeIssue(13, { severity: 'critical', service: 'api' })],
}

function issueDetail(status = 'open') {
  return {
    ...makeIssue(12, { title: XSS_TITLE, sanitized_message: XSS_TITLE, status }),
    latest_stack_trace: XSS_STACK,
    latest_occurrence: {
      id: 501,
      issue_id: 12,
      request_id: 'req-12',
      http_method: 'POST',
      http_path: '/api/v1/admin/ingestion/run',
      http_status: 500,
      context_json: { feed_name: 'Reuters', article_id: 77 },
    },
    status_history: [
      { id: 7, issue_id: 12, from_status: 'open', to_status: 'investigating', changed_by_email: 'admin@parallax.news', note: 'Looking at the feed URL', is_automated: false, created_at: '2026-12-23T03:10:00Z' },
      { id: 8, issue_id: 12, from_status: 'investigating', to_status: 'investigating', changed_by_email: 'admin@parallax.news', note: 'Reproduced on staging', is_automated: false, created_at: '2026-12-23T03:20:00Z' },
    ],
  }
}

const OCCURRENCES = {
  issue_id: 12,
  total: 1,
  skip: 0,
  limit: 10,
  items: [
    {
      id: 501,
      issue_id: 12,
      request_id: 'req-12',
      severity: 'error',
      service: 'rss_ingestion',
      sanitized_message: 'HTTP error 404',
      http_method: 'POST',
      http_path: '/api/v1/admin/ingestion/run',
      http_status: 500,
      release: '0.1.0',
      occurred_at: '2026-12-23T03:00:00Z',
    },
  ],
}

const HEALTH = {
  status: 'healthy',
  checked_at: '2026-12-23T03:25:00Z',
  release: '0.1.0',
  environment: 'production',
  components: { error_pipeline: { healthy: true, queue_size: 0, queue_maxsize: 1000, dropped_events: 0 } },
}

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

/**
 * A pretend backend for fetch(). Every request is recorded in `calls`.
 * `overrides` replaces an answer: { 'GET /summary': () => jsonResponse(...) }
 */
function installBackend(overrides = {}) {
  const calls = []
  global.fetch = vi.fn(async (url, options = {}) => {
    const parsed = new URL(String(url), 'http://backend.test')
    const method = (options.method || 'GET').toUpperCase()
    const call = {
      path: parsed.pathname,
      query: Object.fromEntries(parsed.searchParams),
      method,
      headers: options.headers || {},
      body: options.body ? JSON.parse(options.body) : undefined,
    }
    calls.push(call)

    const short = parsed.pathname.replace('/api/v1/admin/errors', '')
    const key = `${method} ${short.replace(/\/issues\/\d+/, '/issues/:id')}`
    if (overrides[key]) return overrides[key](call)

    switch (key) {
      case 'GET /summary':
        return jsonResponse(SUMMARY)
      case 'GET /services':
        return jsonResponse(SERVICES)
      case 'GET /trends':
        return jsonResponse(TRENDS)
      case 'GET /issues':
        return jsonResponse(ISSUE_LIST)
      case 'GET /issues/:id':
        return jsonResponse(issueDetail())
      case 'GET /issues/:id/occurrences':
        return jsonResponse(OCCURRENCES)
      case 'PATCH /issues/:id/status':
        return jsonResponse(issueDetail(call.body.status))
      case 'POST /issues/:id/notes':
        return jsonResponse({ id: 9, issue_id: 12, from_status: 'open', to_status: 'open', note: call.body.note }, 201)
      case 'GET /export':
        return new Response(call.query.format === 'markdown' ? '# Parallax errors' : '{"issues": []}', { status: 200 })
      case 'GET /health':
        return jsonResponse(HEALTH)
      default:
        return jsonResponse({})
    }
  })
  return calls
}

function signInAs(role = 'ADMIN') {
  sessionStorage.setItem(
    'parallax_session_v2',
    JSON.stringify({
      user: { id: 1, email: 'admin@parallax.news', display_name: 'Admin', role, mfa_enabled: true },
      token: 'admin.jwt.token',
    })
  )
}

// Renders the panel with the real AuthContext authFetch
function PanelWithAuth(props) {
  const { authFetch } = useAuth()
  return <ErrorMonitoringPanel authFetch={authFetch} {...props} />
}

function renderPanel(props = {}) {
  return render(
    <AuthProvider>
      <PanelWithAuth {...props} />
    </AuthProvider>
  )
}

const originalFetch = global.fetch

beforeEach(() => {
  sessionStorage.clear()
  localStorage.clear()
  window.__xssRan = undefined
  signInAs('ADMIN')
})

afterEach(() => {
  global.fetch = originalFetch
  vi.clearAllMocks()
})

// ---------------------------------------------------------------------------

describe('Admin Portal: Error Monitoring section', () => {
  it('adds an Error Monitoring section to the Admin Portal for admins', async () => {
    const calls = installBackend()
    render(
      <AuthProvider>
        <AdminPortal onNavigate={vi.fn()} />
      </AuthProvider>
    )
    fireEvent.click(screen.getByRole('button', { name: 'Error Monitoring' }))
    expect(await screen.findByText('Unique error issues')).toBeDefined()
    expect(calls.some((call) => call.path === '/api/v1/admin/errors/summary')).toBe(true)
  })

  it('keeps ordinary users out and never asks the backend for error data', () => {
    sessionStorage.clear()
    signInAs('USER')
    const calls = installBackend()
    render(
      <AuthProvider>
        <AdminPortal onNavigate={vi.fn()} />
      </AuthProvider>
    )
    expect(screen.getByText('Restricted Area')).toBeDefined()
    expect(screen.queryByRole('button', { name: 'Error Monitoring' })).toBeNull()
    expect(calls.some((call) => call.path.startsWith('/api/v1/admin/errors'))).toBe(false)
  })
})

describe('Monitoring overview and charts (real API shape)', () => {
  it('shows a loading state, then the KPI cards from the backend', async () => {
    installBackend()
    renderPanel()
    expect(screen.getByText('Loading error monitoring data…')).toBeDefined()

    // The number shown on a card, e.g. "143"
    const value = async (title) =>
      (await screen.findByText(title)).closest('.metric-card').querySelector('.metric-value').textContent
    await waitFor(async () => expect(await value('Total error occurrences')).toContain('143'))
    expect(await value('Unique error issues')).toContain('18')
    expect(await value('Critical errors')).toContain('2')
    expect(await value('Unresolved issues')).toContain('9') // 7 open + 2 reopened
    expect(await value('Resolved issues')).toContain('8')
    expect(await value('Most affected service')).toContain('Rss ingestion')
    expect(await value('Error rate')).toContain('6') // 143 ÷ 24 ≈ 6.0
  })

  it('sends the admin Bearer token and a request ID on every monitoring call', async () => {
    const calls = installBackend()
    renderPanel()
    await screen.findByText('Unique error issues')
    const monitoringCalls = calls.filter((call) => call.path.startsWith('/api/v1/admin/errors'))
    expect(monitoringCalls.length).toBeGreaterThanOrEqual(5)
    for (const call of monitoringCalls) {
      expect(call.headers.Authorization).toBe('Bearer admin.jwt.token')
      expect(call.headers['X-Request-ID']).toMatch(/^web-/)
    }
  })

  it('draws the trend, severity, service, frequent and recent views', async () => {
    installBackend()
    renderPanel()
    expect(await screen.findByRole('img', { name: /Error occurrences per hour: 20 in total/ })).toBeDefined()
    expect(screen.getByRole('list', { name: 'Issues by severity' })).toBeDefined()
    expect(within(screen.getByRole('list', { name: 'Error occurrences by service' })).getByText('32')).toBeDefined()
    expect(screen.getAllByText('HTTP error 404: Permanent error, not retrying').length).toBeGreaterThan(0)
    expect(screen.getByText('Recent error activity')).toBeDefined()
  })

  it('asks for a longer window with day buckets', async () => {
    const calls = installBackend()
    renderPanel()
    await screen.findByText('Unique error issues')
    fireEvent.change(screen.getByLabelText('Time window'), { target: { value: '168' } })
    await waitFor(() =>
      expect(calls.some((call) => call.path.endsWith('/trends') && call.query.hours === '168' && call.query.bucket === 'day')).toBe(true)
    )
  })

  it('shows empty states when there are no errors', async () => {
    installBackend({
      'GET /summary': () => jsonResponse({ ...SUMMARY, total_issues: 0, occurrences_in_window: 0, top_issues: [], severity_breakdown: {}, status_breakdown: {} }),
      'GET /services': () => jsonResponse({ window_hours: 24, services: [] }),
      'GET /trends': () => jsonResponse({ ...TRENDS, points: [] }),
      'GET /issues': () => jsonResponse({ total: 0, skip: 0, limit: 20, items: [] }),
    })
    renderPanel()
    expect(await screen.findByText('No errors in this period')).toBeDefined()
    expect(await screen.findByText('No error issues')).toBeDefined()
    expect(screen.getByText('No service had errors in this window.')).toBeDefined()
  })
})

describe('Error list: search, filters and pages', () => {
  it('lists issues with every required column', async () => {
    installBackend()
    renderPanel()
    const table = await screen.findByRole('table', { name: 'Grouped error issues' })
    for (const header of ['Severity', 'Error code', 'Service', 'Error message', 'Occurrences', 'First seen', 'Last seen', 'Status', 'Release']) {
      expect(within(table).getByRole('columnheader', { name: header })).toBeDefined()
    }
    expect(within(table).getAllByText('RSS_FETCH_ERROR').length).toBe(2)
  })

  it('sends search, severity, service, status, release and sort to the backend', async () => {
    const calls = installBackend()
    renderPanel()
    await screen.findByRole('table', { name: 'Grouped error issues' })

    fireEvent.change(screen.getByLabelText('Search'), { target: { value: 'feed' } })
    fireEvent.change(screen.getByLabelText('Severity'), { target: { value: 'critical' } })
    fireEvent.change(screen.getByLabelText('Service'), { target: { value: 'rss_ingestion' } })
    fireEvent.change(screen.getByLabelText('Status'), { target: { value: 'open' } })
    fireEvent.change(screen.getByLabelText('Release'), { target: { value: '0.1.0' } })
    fireEvent.change(screen.getByLabelText('Sort by'), { target: { value: 'occurrence_count:desc' } })

    await waitFor(() => {
      const last = calls.filter((call) => call.path.endsWith('/issues') && call.query.limit === '20').at(-1)
      expect(last.query).toMatchObject({
        search: 'feed',
        severity: 'critical',
        service: 'rss_ingestion',
        status: 'open',
        release: '0.1.0',
        sort_by: 'occurrence_count',
        sort_order: 'desc',
        skip: '0',
      })
    })
  })

  it('pages through results with skip and limit', async () => {
    const calls = installBackend()
    renderPanel()
    await screen.findByRole('table', { name: 'Grouped error issues' })
    fireEvent.click(screen.getByRole('button', { name: /next/i }))
    await waitFor(() =>
      expect(calls.some((call) => call.path.endsWith('/issues') && call.query.skip === '20' && call.query.limit === '20')).toBe(true)
    )
  })

  it('narrows the shown page by last-seen date and says it is this page only', async () => {
    installBackend()
    renderPanel()
    await screen.findByRole('table', { name: 'Grouped error issues' })
    fireEvent.change(screen.getByLabelText('Last seen from'), { target: { value: '2027-01-01' } })
    expect(await screen.findByText('No issues in this date range')).toBeDefined()
    expect(screen.getByText(/the backend has no date filter yet/)).toBeDefined()
  })
})

describe('Safe rendering of log content', () => {
  it('shows HTML and scripts in messages and stack traces as plain text', async () => {
    installBackend()
    const { container } = renderPanel()
    await screen.findByRole('table', { name: 'Grouped error issues' })
    expect(screen.getAllByText(XSS_TITLE).length).toBeGreaterThan(0)
    expect(container.querySelector('img')).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'View details of issue 12' }))
    const stack = await screen.findByText(/Traceback \(most recent call last\)/)
    expect(stack.tagName).toBe('PRE')
    expect(stack.textContent).toContain('<script>')
    expect(container.querySelector('script')).toBeNull()
    expect(window.__xssRan).toBeUndefined()
  })
})

describe('Error details, workflow and notes', () => {
  async function openDetails(overrides) {
    const calls = installBackend(overrides)
    renderPanel()
    await screen.findByRole('table', { name: 'Grouped error issues' })
    fireEvent.click(screen.getByRole('button', { name: 'View details of issue 12' }))
    await screen.findByText(/Traceback/)
    return calls
  }

  it('shows the diagnostic facts, related records and occurrence history', async () => {
    await openDetails()
    const details = screen.getByText('Error issue #12').closest('.em-details')
    for (const label of ['Error ID', 'Exception type', 'Source file', 'Function', 'Line', 'Request ID']) {
      expect(within(details).getAllByText(label).length).toBeGreaterThan(0)
    }
    expect(within(details).getByText('app/services/rss_ingestion.py')).toBeDefined()
    expect(within(details).getByText('fetch_and_parse_feed')).toBeDefined()
    expect(within(details).getByText('355')).toBeDefined()
    expect(within(details).getByText('Reuters')).toBeDefined() // related feed
    expect(within(details).getByText('77')).toBeDefined() // related article
    expect(within(details).getByText('Reproduced on staging')).toBeDefined() // investigation note
    expect(within(details).getByText('Looking at the feed URL')).toBeDefined() // resolution history
    expect(within(details).getByText('Occurrence history (1)')).toBeDefined()
  })

  it('finds occurrences by request ID (request correlation)', async () => {
    const calls = await openDetails()
    fireEvent.change(screen.getByLabelText('Find by request ID'), { target: { value: 'web-3F9A1C02B7D4' } })
    fireEvent.click(screen.getByRole('button', { name: 'Find' }))
    await waitFor(() =>
      expect(calls.some((call) => call.path.endsWith('/occurrences') && call.query.request_id === 'web-3F9A1C02B7D4')).toBe(true)
    )
  })

  it('copies diagnostic information', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    await openDetails()
    fireEvent.click(screen.getByRole('button', { name: 'Copy request ID' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('req-12'))
    fireEvent.click(screen.getByRole('button', { name: 'Copy diagnostic summary' }))
    await waitFor(() => expect(writeText.mock.calls.at(-1)[0]).toContain('# Parallax error issue #12'))
    expect(writeText.mock.calls.at(-1)[0]).not.toContain('admin@parallax.news')
  })

  it('changes the status with a note and shows success', async () => {
    const calls = await openDetails()
    fireEvent.change(screen.getByLabelText('New status'), { target: { value: 'resolved' } })
    fireEvent.change(screen.getByLabelText('Note (optional)'), { target: { value: 'Replaced the feed URL' } })
    fireEvent.click(screen.getByRole('button', { name: 'Update status' }))
    expect(await screen.findByText('Status changed to Resolved.')).toBeDefined()
    const patch = calls.find((call) => call.method === 'PATCH')
    expect(patch.path).toBe('/api/v1/admin/errors/issues/12/status')
    expect(patch.body).toEqual({ status: 'resolved', note: 'Replaced the feed URL' })
  })

  it('offers every workflow status except the current one', async () => {
    await openDetails()
    const options = within(screen.getByLabelText('New status')).getAllByRole('option').map((option) => option.value)
    expect(options).toEqual(['', 'acknowledged', 'investigating', 'resolved', 'reopened', 'ignored'])
  })

  it('shows the failure when a status change is refused', async () => {
    await openDetails({ 'PATCH /issues/:id/status': () => jsonResponse({ detail: 'Invalid transition' }, 422) })
    fireEvent.change(screen.getByLabelText('New status'), { target: { value: 'acknowledged' } })
    fireEvent.click(screen.getByRole('button', { name: 'Update status' }))
    expect(await screen.findByText(/Invalid transition \(HTTP 422\)/)).toBeDefined()
  })

  it('adds an investigation note', async () => {
    const calls = await openDetails()
    fireEvent.change(screen.getByLabelText('Note'), { target: { value: 'Waiting for the publisher' } })
    fireEvent.click(screen.getByRole('button', { name: 'Add note' }))
    expect(await screen.findByText('Note added.')).toBeDefined()
    const post = calls.find((call) => call.method === 'POST' && call.path.endsWith('/notes'))
    expect(post.body).toEqual({ note: 'Waiting for the publisher' })
  })
})

describe('Diagnostic exports', () => {
  it('exports the filtered results as JSON and Markdown', async () => {
    const calls = installBackend()
    renderPanel()
    await screen.findByRole('table', { name: 'Grouped error issues' })
    fireEvent.change(screen.getByLabelText('Severity'), { target: { value: 'critical' } })
    const table = screen.getByText(/match the filters/).closest('.em-issue-table')
    fireEvent.click(within(table).getByRole('button', { name: 'Export Markdown' }))
    await waitFor(() => expect(saveTextFile).toHaveBeenCalledWith('parallax-errors-export.md', '# Parallax errors', 'text/markdown'))
    const exportCall = calls.find((call) => call.path.endsWith('/export'))
    expect(exportCall.query).toMatchObject({ format: 'markdown', severity: 'critical', limit: '200' })

    fireEvent.click(within(table).getByRole('button', { name: 'Export JSON' }))
    await waitFor(() => expect(saveTextFile).toHaveBeenCalledWith('parallax-errors-export.json', '{"issues": []}', 'application/json'))
  })

  it('exports a single issue', async () => {
    const calls = installBackend()
    renderPanel()
    await screen.findByRole('table', { name: 'Grouped error issues' })
    fireEvent.click(screen.getByRole('button', { name: 'View details of issue 12' }))
    const details = (await screen.findByText('Error issue #12')).closest('.em-details')
    fireEvent.click(within(details).getByRole('button', { name: 'Export JSON' }))
    await waitFor(() => expect(saveTextFile).toHaveBeenCalledWith('parallax-error-issue-12.json', '{"issues": []}', 'application/json'))
    expect(calls.find((call) => call.path.endsWith('/export')).query.issue_id).toBe('12')
  })
})

describe('Access problems and network failures', () => {
  it('stops and explains when the backend refuses access (403, e.g. MFA not verified)', async () => {
    installBackend({ 'GET /summary': () => jsonResponse({ detail: 'Forbidden' }, 403) })
    renderPanel({ onSignIn: vi.fn() })
    expect(await screen.findByText('Not allowed.')).toBeDefined()
    expect(screen.getByText(/verified MFA is required/)).toBeDefined()
    expect(screen.queryByText('Unique error issues')).toBeNull()
  })

  it('asks to sign in again when the session has expired (401 after refresh fails)', async () => {
    installBackend({
      'GET /summary': () => jsonResponse({ detail: 'Not authenticated' }, 401),
      'POST /api/v1/auth/refresh': () => jsonResponse({ detail: 'expired' }, 401),
    })
    const onSignIn = vi.fn()
    renderPanel({ onSignIn })
    expect(await screen.findByText('Please sign in again.')).toBeDefined()
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(onSignIn).toHaveBeenCalled()
  })

  it('keeps working and says so when the backend is unreachable', async () => {
    global.fetch = vi.fn().mockRejectedValue(new TypeError('Failed to fetch'))
    renderPanel()
    expect(await screen.findByText('Backend unreachable:')).toBeDefined()
  })
})

describe('Near-real-time polling', () => {
  afterEach(() => {
    vi.useRealTimers()
  })

  it('waits longer after each failure, up to 5 minutes', () => {
    expect(nextPollDelay(30000, 0)).toBe(30000)
    expect(nextPollDelay(30000, 1)).toBe(60000)
    expect(nextPollDelay(30000, 2)).toBe(120000)
    expect(nextPollDelay(30000, 20)).toBe(MAX_POLL_DELAY_MS)
  })

  it('refreshes on a timer and pauses while the tab is hidden', async () => {
    vi.useFakeTimers()
    const task = vi.fn().mockResolvedValue(true)
    let visibility = 'visible'
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => visibility })

    const { unmount } = renderHook(() => usePolling(task, { intervalMs: 1000 }))
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1000)
    })
    expect(task).toHaveBeenCalledTimes(1)

    visibility = 'hidden'
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(task).toHaveBeenCalledTimes(1) // paused while hidden

    visibility = 'visible'
    await act(async () => {
      document.dispatchEvent(new Event('visibilitychange'))
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(task).toHaveBeenCalledTimes(2) // refreshed right away when shown again

    unmount()
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000)
    })
    expect(task).toHaveBeenCalledTimes(2) // stopped after unmount
    delete document.visibilityState
  })

  it('does not poll when switched off', async () => {
    vi.useFakeTimers()
    const task = vi.fn().mockResolvedValue(true)
    renderHook(() => usePolling(task, { intervalMs: 1000, enabled: false }))
    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(task).not.toHaveBeenCalled()
  })
})

describe('Helpers', () => {
  it('computes overview numbers only from backend values', () => {
    const numbers = computeOverview(SUMMARY, SERVICES)
    expect(numbers).toMatchObject({ occurrences: 143, uniqueIssues: 18, critical: 2, unresolved: 9, resolved: 8, perHour: 6 })
    expect(numbers.topService.service).toBe('rss_ingestion')
    expect(computeOverview(null, null)).toBeNull()
  })

  it('filters by last-seen dates', () => {
    const issues = [makeIssue(1, { last_seen_at: '2026-12-01T10:00:00Z' }), makeIssue(2, { last_seen_at: '2026-12-20T10:00:00Z' })]
    expect(filterByLastSeen(issues, '2026-12-10', '').map((issue) => issue.id)).toEqual([2])
    expect(filterByLastSeen(issues, '', '')).toBe(issues)
  })

  it('finds related records and builds a shareable summary without e-mails', () => {
    expect(findRelatedRecords({ article_id: 5, job_id: 'run-2', note: 'x', nested: { a: 1 } })).toEqual([
      { key: 'article_id', value: '5' },
      { key: 'job_id', value: 'run-2' },
    ])
    const text = buildDiagnosticSummary(issueDetail())
    expect(text).toContain('fetch_and_parse_feed')
    expect(text).not.toContain('admin@parallax.news')
  })

  it('builds query strings without empty values', () => {
    expect(toQueryString({ a: 1, b: '', c: undefined, d: 'x y' })).toBe('?a=1&d=x+y')
  })

  it('maps API answers to plain messages', async () => {
    const api = createErrorMonitoringApi(async () => jsonResponse({ detail: 'Forbidden' }, 403))
    const error = await api.getSummary().catch((e) => e)
    expect(error.status).toBe(403)
    expect(error.message).toMatch(/verified MFA/)
  })
})

describe('Mobile layout', () => {
  it('stacks the charts and forms into one column on small screens', () => {
    const monitoringCss = readFileSync(`${process.cwd()}/src/styles/monitoring.css`, 'utf8') // tests run from frontend/
    expect(monitoringCss).toMatch(/@media \(max-width: 900px\)[\s\S]*\.em-grid,\s*\.em-forms\s*\{\s*grid-template-columns: minmax\(0, 1fr\)/)
    expect(monitoringCss).toContain('overflow-wrap: anywhere')
  })
})
