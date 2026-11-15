import { describe, it, expect, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react'
import React from 'react'
import App from '../App'
import { pageToHash, hashToPage } from '../utils/pageUrl'
import { toSchedulerStatus, toDashboardSummary } from '../api/normalize'

// ---------------------------------------------------------------------------
// Helpers for the live-mode tests (the app talks to a pretend real backend)
// ---------------------------------------------------------------------------

// Replace fetch() with one that answers by URL: routes = [[text in URL, status, body], ...]
// The first route whose text is in the URL answers. Anything else answers 404.
function stubBackend(routes) {
  const fakeFetch = vi.fn(async (url) => {
    const route = routes.find(([part]) => String(url).includes(part))
    const [, status, body] = route || [null, 404, { detail: 'Not Found' }]
    return { ok: status >= 200 && status < 300, status, text: async () => JSON.stringify(body) }
  })
  vi.stubGlobal('fetch', fakeFetch)
  return fakeFetch
}

// Fresh copies of the app modules in live mode (VITE_USE_MOCK_DATA=false)
async function goLive() {
  vi.stubEnv('VITE_USE_MOCK_DATA', 'false')
  vi.resetModules()
}

const calledUrls = (fakeFetch) => fakeFetch.mock.calls.map(([url]) => String(url))

const SCHEDULER_ON = {
  enabled: true,
  is_running: true,
  interval_minutes: 60,
  total_runs: 2,
  failed_runs: 0,
  last_run_time: '2026-11-14T10:00:00+00:00',
  last_run_summary: { status: 'success', articles_inserted: 5, feed_errors: 1, elapsed_seconds: 3.2 },
}

const SUMMARY = {
  total_articles: 82,
  total_sources: 4,
  total_stories: 25,
  total_events: 50,
  total_comparisons: 1,
  total_reports: 2,
  total_flagged_ai_articles: 3,
  embedding_provider: 'sentence-transformers',
  embedding_dimension: 384,
  qdrant_mode: '',
}

// ---------------------------------------------------------------------------
// Page address (13 November): Back / Forward and links
// ---------------------------------------------------------------------------

describe('page address helpers', () => {
  it('writes the page and its settings into the hash', () => {
    expect(pageToHash('dashboard')).toBe('#/dashboard')
    expect(pageToHash('articles', { sourceId: 3 })).toBe('#/articles?sourceId=3')
    expect(pageToHash('stories', { name: 'event', eventId: 12 })).toBe('#/stories?name=event&eventId=12')
    // Empty values are left out
    expect(pageToHash('articles', { sourceId: null, articleId: undefined })).toBe('#/articles')
  })

  it('reads the page back, with number IDs as numbers', () => {
    expect(hashToPage('#/stories?name=event&eventId=12')).toEqual({
      tab: 'stories',
      params: { name: 'event', eventId: 12 },
    })
    expect(hashToPage('#/sources')).toEqual({ tab: 'sources', params: null })
  })

  it('opens the dashboard for an empty or unknown address', () => {
    expect(hashToPage('')).toEqual({ tab: 'dashboard', params: null })
    expect(hashToPage('#/nonsense?x=1').tab).toBe('dashboard')
  })
})

describe('App navigation with the browser address', () => {
  it('puts the open page in the address and follows the Back button', async () => {
    const { container } = render(<App />)
    fireEvent.click(container.querySelector('#nav-sources'))
    expect(window.location.hash).toBe('#/sources')
    expect(screen.getByRole('heading', { level: 1, name: 'News Sources' })).toBeDefined()

    // What the browser does on Back: the address changes, then "popstate"
    act(() => {
      window.history.replaceState(null, '', '#/articles')
      window.dispatchEvent(new PopStateEvent('popstate'))
    })
    expect(await screen.findByRole('heading', { level: 1, name: 'Articles' })).toBeDefined()
  })

  it('opens the page the address points to when the app starts', () => {
    window.history.replaceState(null, '', '#/reports')
    render(<App />)
    expect(screen.getByRole('heading', { level: 1, name: 'Reports' })).toBeDefined()
  })
})

// ---------------------------------------------------------------------------
// Checking backend replies
// ---------------------------------------------------------------------------

describe('toSchedulerStatus', () => {
  it('keeps the status and the last run the backend sent', () => {
    const status = toSchedulerStatus(SCHEDULER_ON)
    expect(status.enabled).toBe(true)
    expect(status.interval_minutes).toBe(60)
    expect(status.total_runs).toBe(2)
    expect(status.last_run).toEqual({ status: 'success', articles_inserted: 5, feed_errors: 1, error: '' })
  })

  it('handles "no run yet" and a failed run', () => {
    expect(toSchedulerStatus({ ...SCHEDULER_ON, last_run_summary: null, last_run_time: null }).last_run).toBeNull()
    const failed = toSchedulerStatus({ ...SCHEDULER_ON, last_run_summary: { status: 'failed', error: 'timeout' } })
    expect(failed.last_run.status).toBe('failed')
    expect(failed.last_run.error).toBe('timeout')
    expect(failed.last_run.articles_inserted).toBeNull()
  })

  it('rejects a reply without "enabled"', () => {
    expect(() => toSchedulerStatus({ interval_minutes: 60 })).toThrow('scheduler status in an unexpected format')
  })
})

describe('toDashboardSummary', () => {
  it('keeps the totals and an empty Qdrant mode', () => {
    const summary = toDashboardSummary(SUMMARY)
    expect(summary.total_articles).toBe(82)
    expect(summary.qdrant_mode).toBe('')
  })

  it('rejects a missing or negative total', () => {
    expect(() => toDashboardSummary({ ...SUMMARY, total_reports: undefined })).toThrow('unexpected format')
    expect(() => toDashboardSummary({ ...SUMMARY, total_articles: -1 })).toThrow('unexpected format')
  })
})

// ---------------------------------------------------------------------------
// Live mode: the right endpoint, method and response handling
// ---------------------------------------------------------------------------

describe('API calls in live mode', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  it('reads the scheduler status from GET /ingestion/scheduler/status', async () => {
    await goLive()
    const fakeFetch = stubBackend([['/ingestion/scheduler/status', 200, SCHEDULER_ON]])
    const api = await import('../api/newsApi')

    const status = await api.fetchSchedulerStatus()
    expect(calledUrls(fakeFetch)).toEqual(['http://backend.test/api/ingestion/scheduler/status'])
    expect(status.total_runs).toBe(2)
  })

  it('reads every dashboard total from GET /dashboard/summary', async () => {
    await goLive()
    const fakeFetch = stubBackend([['/dashboard/summary', 200, SUMMARY]])
    const api = await import('../api/newsApi')

    expect((await api.fetchDashboardSummary()).total_flagged_ai_articles).toBe(3)
    expect(calledUrls(fakeFetch)).toEqual(['http://backend.test/api/dashboard/summary'])
  })

  it('runs the duplicate check with POST /articles/{id}/detect-duplicates', async () => {
    await goLive()
    const fakeFetch = stubBackend([
      [
        '/articles/9/detect-duplicates',
        200,
        {
          article_id: 9,
          is_duplicate: true,
          duplicate_type: 'near_duplicate',
          canonical_article_id: 3,
          similarity_score: 0.92,
          reason: 'Shingle overlap 0.92',
        },
      ],
    ])
    const api = await import('../api/newsApi')

    const result = await api.checkArticleDuplicates(9)
    expect(fakeFetch.mock.calls[0][0]).toBe('http://backend.test/api/articles/9/detect-duplicates')
    expect(fakeFetch.mock.calls[0][1].method).toBe('POST')
    expect(result.duplicate_type).toBe('near_duplicate')
    expect(result.canonical_article_id).toBe(3)
  })

  it('finds the newest collection time among the newest articles', async () => {
    await goLive()
    stubBackend([
      [
        '/api/articles',
        200,
        [
          { id: 1, title: 'A', published_at: '2026-11-14T09:00:00Z', retrieved_at: '2026-11-14T09:30:00Z' },
          { id: 2, title: 'B', published_at: '2026-11-14T08:00:00Z', retrieved_at: '2026-11-14T11:00:00Z' },
          { id: 3, title: 'C', published_at: '2026-11-14T07:00:00Z', retrieved_at: null },
        ],
      ],
    ])
    const api = await import('../api/newsApi')

    expect(await api.fetchLatestCollectionTime()).toEqual({
      latestRetrievedAt: '2026-11-14T11:00:00Z',
      articlesChecked: 3,
    })
  })
})

// ---------------------------------------------------------------------------
// Live mode: what the screens show
// ---------------------------------------------------------------------------

describe('screens in live mode', () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  async function renderIngestionPanel(schedulerRoute) {
    await goLive()
    const fakeFetch = stubBackend([schedulerRoute, ['/api/articles', 200, []]])
    const { IngestionPanel } = await import('../components/IngestionPanel')
    render(<IngestionPanel isAvailable onRun={vi.fn()} />)
    return fakeFetch
  }

  it('shows the automatic collection from the scheduler status', async () => {
    await renderIngestionPanel(['/ingestion/scheduler/status', 200, SCHEDULER_ON])
    const line = await screen.findByTestId('scheduler-status')
    await waitFor(() => expect(line.textContent).toContain('On, every 60 minutes'))
    expect(line.textContent).toContain('2 automatic runs since the backend started')
    expect(line.textContent).toContain('5 new articles')
  })

  it('says when the automatic collection is off', async () => {
    await renderIngestionPanel(['/ingestion/scheduler/status', 200, { ...SCHEDULER_ON, enabled: false }])
    const line = await screen.findByTestId('scheduler-status')
    await waitFor(() => expect(line.textContent).toContain('Off'))
  })

  it('says when the scheduler status cannot be loaded (older backend)', async () => {
    await renderIngestionPanel(['/ingestion/scheduler/status', 404, { detail: 'Not Found' }])
    const line = await screen.findByTestId('scheduler-status')
    await waitFor(() => expect(line.textContent).toContain('Status could not be loaded'))
    // The manual button still works without it
    expect(screen.getByRole('button', { name: 'Run News Collection' }).disabled).toBe(false)
  })

  it('recovers the collection notes with "Reload collection status" after the backend comes back', async () => {
    await goLive()
    // The backend is down for the first requests, then answers again
    let isBackendUp = false
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url) => {
        if (!isBackendUp) throw new TypeError('Failed to fetch')
        const body = String(url).includes('/ingestion/scheduler/status') ? SCHEDULER_ON : []
        return { ok: true, status: 200, text: async () => JSON.stringify(body) }
      })
    )
    const { IngestionPanel } = await import('../components/IngestionPanel')
    render(<IngestionPanel isAvailable onRun={vi.fn()} />)

    const line = await screen.findByTestId('scheduler-status')
    await waitFor(() => expect(line.textContent).toContain('Status could not be loaded'))
    expect(screen.getByTestId('latest-collection').textContent).toContain('Could not be loaded')

    isBackendUp = true
    fireEvent.click(screen.getByRole('button', { name: 'Reload collection status' }))
    await waitFor(() => expect(line.textContent).toContain('On, every 60 minutes'))
    expect(screen.getByTestId('latest-collection').textContent).toContain('No articles collected yet')
    // Nothing failed any more, so the button goes away
    expect(screen.queryByRole('button', { name: 'Reload collection status' })).toBeNull()
  })

  it('shows the dashboard summary totals and the semantic engine', async () => {
    await goLive()
    const fakeFetch = stubBackend([
      ['/dashboard/summary', 200, SUMMARY],
      ['/ingestion/scheduler/status', 200, SCHEDULER_ON],
      ['/ingestion/feeds', 200, []],
      ['/articles/ai-detection/flagged', 200, []],
      ['/api/stories', 200, []],
      ['/api/articles', 200, []],
      ['/api/sources', 200, []],
    ])
    const { Dashboard } = await import('../pages/Dashboard')
    render(<Dashboard />)

    const engine = await screen.findByTestId('semantic-engine')
    expect(engine.textContent).toContain('sentence-transformers')
    expect(engine.textContent).toContain('384-dimensional embeddings')
    expect(engine.textContent).toContain('not reported by the backend')
    // Exact totals come from the summary: the lists are not counted page by page
    expect(calledUrls(fakeFetch)).not.toContain('http://backend.test/api/events?limit=100&skip=0')
  })

  it('counts page by page when the backend has no summary route', async () => {
    await goLive()
    const fakeFetch = stubBackend([
      ['/ingestion/scheduler/status', 200, SCHEDULER_ON],
      ['/ingestion/feeds', 200, []],
      ['/articles/ai-detection/flagged', 200, []],
      ['/api/stories', 200, []],
      ['/api/events', 200, []],
      ['/api/comparisons', 200, []],
      ['/api/reports', 200, []],
      ['/api/articles', 200, []],
      ['/api/sources', 200, []],
    ])
    const { Dashboard } = await import('../pages/Dashboard')
    render(<Dashboard />)

    await waitFor(() =>
      expect(calledUrls(fakeFetch)).toContain('http://backend.test/api/events?limit=100&skip=0')
    )
    // No summary means no "Semantic engine" line (nothing is made up)
    expect(screen.queryByTestId('semantic-engine')).toBeNull()
  })

  it('runs the duplicate check and opens the earlier article', async () => {
    await goLive()
    stubBackend([
      [
        '/detect-duplicates',
        200,
        {
          article_id: 9,
          is_duplicate: true,
          duplicate_type: 'near_duplicate',
          canonical_article_id: 3,
          similarity_score: 0.92,
          reason: 'Shingle overlap 0.92',
        },
      ],
    ])
    const { DuplicateCheckSection } = await import('../components/DuplicateCheckSection')
    const onOpenArticle = vi.fn()
    render(<DuplicateCheckSection articleId={9} onOpenArticle={onOpenArticle} />)

    expect(screen.getByTestId('duplicate-status').textContent).toContain('Not marked as a duplicate')
    fireEvent.click(screen.getByRole('button', { name: 'Check for duplicates' }))

    const result = await screen.findByTestId('duplicate-result')
    expect(result.textContent).toContain('Near-duplicate')
    expect(result.textContent).toContain('92%')
    fireEvent.click(screen.getByRole('button', { name: 'Open the earlier article (#3)' }))
    expect(onOpenArticle).toHaveBeenCalledWith(3)
  })

  it('shows the error when the duplicate check fails', async () => {
    await goLive()
    stubBackend([['/detect-duplicates', 500, { detail: 'Duplicate detection failed: boom' }]])
    const { DuplicateCheckSection } = await import('../components/DuplicateCheckSection')
    render(<DuplicateCheckSection articleId={9} />)

    fireEvent.click(screen.getByRole('button', { name: 'Check for duplicates' }))
    expect(await screen.findByText('Could not check for duplicates.')).toBeDefined()
    expect(screen.getByText(/Duplicate detection failed: boom/)).toBeDefined()
  })
})
