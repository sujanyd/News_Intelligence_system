import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import React from 'react'
import ErrorBoundary from '../components/ErrorBoundary'
import ErrorFallback from '../components/ErrorFallback'
import { apiGet, ApiError } from '../api/client'
import {
  APP_RELEASE,
  buildPayload,
  cleanRequestId,
  configureErrorReporter,
  createReferenceId,
  currentRoute,
  endpointPath,
  installGlobalErrorListeners,
  parseStackLocation,
  reportApiFailure,
  reportError,
  resetErrorReporter,
  sanitizeText,
} from '../monitoring/errorReporter'

// Fields the backend accepts (FrontendErrorTelemetryRequest, extra="forbid")
const ALLOWED_FIELDS = [
  'message',
  'exception_type',
  'error_code',
  'severity',
  'source_file',
  'function_name',
  'line_number',
  'stack_trace',
  'route',
  'component_stack',
  'request_id',
  'release',
  'browser_info',
  'http_status',
  'api_endpoint',
  'metadata',
]

// Switches the reporter on with a fake "send" so nothing leaves the test
function useFakeTransport() {
  const transport = vi.fn().mockResolvedValue({ accepted: true })
  configureErrorReporter({ enabled: true, transport })
  return transport
}

function jsonResponse(body, status = 200, headers = {}) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json', ...headers },
  })
}

beforeEach(() => {
  resetErrorReporter()
})

afterEach(() => {
  resetErrorReporter()
  vi.restoreAllMocks()
})

describe('sanitizeText (no secrets or personal data leave the browser)', () => {
  it('removes tokens, passwords, e-mails and database passwords', () => {
    const jwt = 'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.c2lnbmF0dXJlLXNpZ25hdHVyZQ'
    const text = sanitizeText(
      `token=${jwt} Authorization: Bearer abc.def.ghi password=hunter2 mail me at ana@example.com postgresql://user:s3cret@db:5432/x`
    )
    expect(text).not.toContain(jwt)
    expect(text).not.toContain('abc.def.ghi')
    expect(text).not.toContain('hunter2')
    expect(text).not.toContain('ana@example.com')
    expect(text).not.toContain('s3cret')
    expect(text).toContain('[REDACTED')
  })

  it('leaves ordinary error text alone', () => {
    expect(sanitizeText("Cannot read properties of undefined (reading 'title')")).toBe(
      "Cannot read properties of undefined (reading 'title')"
    )
  })
})

describe('buildPayload (matches the backend contract)', () => {
  it('only uses allowed fields and never sends the query string of the route', () => {
    window.history.replaceState(null, '', '/#/articles?articleId=42&search=private')
    const error = new TypeError('Cannot read title')
    error.stack = 'TypeError: Cannot read title\n    at ArticleRow (http://localhost:5173/src/pages/Articles.jsx?t=1:142:18)'
    const payload = buildPayload(error, { kind: 'render', errorCode: 'REACT_RENDER_ERROR', componentName: 'Articles page' })

    for (const key of Object.keys(payload)) expect(ALLOWED_FIELDS).toContain(key)
    expect(payload.message).toBe('Cannot read title')
    expect(payload.exception_type).toBe('TypeError')
    expect(payload.error_code).toBe('REACT_RENDER_ERROR')
    expect(payload.route).toBe('/#/articles')
    expect(payload.source_file).toBe('src/pages/Articles.jsx')
    expect(payload.line_number).toBe(142)
    expect(payload.function_name).toBe('Articles page')
    expect(payload.release).toBe(APP_RELEASE)
    expect(Object.keys(payload.metadata).length).toBeLessThanOrEqual(20)
  })

  it('stays under the 16 KB body limit even with a huge stack trace', () => {
    const error = new Error('x'.repeat(5000))
    error.stack = 'Error\n' + '    at f (http://localhost/src/a.js:1:1)\n'.repeat(2000)
    const payload = buildPayload(error, { componentStack: 'in A\n'.repeat(2000) })
    expect(payload.message.length).toBeLessThanOrEqual(1000)
    expect(new TextEncoder().encode(JSON.stringify(payload)).length).toBeLessThan(16384)
  })

  it('reads the error location from Chrome and Firefox stack traces', () => {
    expect(parseStackLocation('Error: x\n    at doThing (http://h/src/x.js:10:2)')).toEqual({
      functionName: 'doThing',
      sourceFile: 'src/x.js',
      lineNumber: 10,
    })
    expect(parseStackLocation('doThing@http://h/src/y.js:7:3')).toEqual({
      functionName: 'doThing',
      sourceFile: 'src/y.js',
      lineNumber: 7,
    })
    expect(parseStackLocation(undefined)).toEqual({})
  })

  it('cleans endpoints, routes and request IDs', () => {
    expect(endpointPath('http://backend.test/api/v1/articles?search=secret')).toBe('/api/v1/articles')
    expect(cleanRequestId('web-ABC_1.2')).toBe('web-ABC_1.2')
    expect(cleanRequestId('<script>')).toBeNull()
    expect(createReferenceId()).toMatch(/^ERR-[0-9A-F]{12}$/)
    window.history.replaceState(null, '', '/')
    expect(currentRoute()).toBe('/')
  })
})

describe('reportError (sending, limits and recursion guard)', () => {
  it('sends nothing while switched off (tests and mock mode default)', async () => {
    const transport = vi.fn()
    configureErrorReporter({ transport })
    const referenceId = reportError(new Error('boom'))
    await Promise.resolve()
    expect(transport).not.toHaveBeenCalled()
    expect(referenceId).toMatch(/^ERR-/)
  })

  it('sends the report with its reference ID as request_id', async () => {
    const transport = useFakeTransport()
    const referenceId = reportError(new Error('boom'), { kind: 'runtime' })
    await waitFor(() => expect(transport).toHaveBeenCalledTimes(1))
    const [payload, sentId] = transport.mock.calls[0]
    expect(sentId).toBe(referenceId)
    expect(payload.request_id).toBe(referenceId)
    expect(payload.message).toBe('boom')
  })

  it('sends the same error only once a minute', async () => {
    const transport = useFakeTransport()
    reportError(new Error('same'))
    reportError(new Error('same'))
    reportError(new Error('same'))
    await waitFor(() => expect(transport).toHaveBeenCalledTimes(1))
  })

  it('sends at most 10 reports a minute, so a broken page cannot flood the backend', async () => {
    const transport = useFakeTransport()
    for (let i = 0; i < 25; i += 1) reportError(new Error(`error ${i}`))
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(transport).toHaveBeenCalledTimes(10)
  })

  it('never reports its own failures (no endless loop)', async () => {
    const transport = vi.fn().mockRejectedValue(new Error('telemetry down'))
    configureErrorReporter({ enabled: true, transport })
    const unhandled = vi.fn()
    window.addEventListener('unhandledrejection', unhandled)
    reportError(new Error('first'))
    await new Promise((resolve) => setTimeout(resolve, 0))
    window.removeEventListener('unhandledrejection', unhandled)
    expect(transport).toHaveBeenCalledTimes(1)
    expect(unhandled).not.toHaveBeenCalled()
  })

  it('ignores failures of the telemetry endpoint itself', async () => {
    const transport = useFakeTransport()
    reportApiFailure({ endpoint: '/api/v1/telemetry/frontend-errors', status: 500, message: 'x', reason: 'http' })
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(transport).not.toHaveBeenCalled()
  })
})

describe('global listeners (runtime errors and unhandled Promises)', () => {
  it('reports an uncaught error and a failed Promise', async () => {
    const transport = useFakeTransport()
    const stop = installGlobalErrorListeners(window)
    try {
      window.dispatchEvent(new ErrorEvent('error', { message: 'x is not defined', error: new ReferenceError('x is not defined') }))
      const rejection = new Event('unhandledrejection')
      rejection.reason = new Error('load failed')
      window.dispatchEvent(rejection)
      await waitFor(() => expect(transport).toHaveBeenCalledTimes(2))
      const codes = transport.mock.calls.map(([payload]) => payload.error_code)
      expect(codes).toEqual(['JS_RUNTIME_ERROR', 'UNHANDLED_REJECTION'])
      expect(transport.mock.calls[0][0].exception_type).toBe('ReferenceError')
    } finally {
      stop()
    }
  })

  it('ignores a failed image or script download (no error object)', async () => {
    const transport = useFakeTransport()
    const stop = installGlobalErrorListeners(window)
    try {
      window.dispatchEvent(new Event('error'))
      await new Promise((resolve) => setTimeout(resolve, 0))
      expect(transport).not.toHaveBeenCalled()
    } finally {
      stop()
    }
  })
})

describe('ErrorBoundary reporting and safe fallback', () => {
  function Broken() {
    throw new Error('Broken widget token=abc123secret')
  }

  it('reports the crash with the page name and shows a reference ID', async () => {
    vi.spyOn(console, 'error').mockImplementation(() => {})
    const transport = useFakeTransport()
    render(
      <ErrorBoundary name="articles page" onGoHome={vi.fn()}>
        <Broken />
      </ErrorBoundary>
    )
    await waitFor(() => expect(transport).toHaveBeenCalledTimes(1))
    const [payload, referenceId] = transport.mock.calls[0]
    expect(payload.error_code).toBe('REACT_RENDER_ERROR')
    expect(payload.function_name).toBe('articles page')
    expect(payload.component_stack).toBeTruthy()
    expect(payload.message).not.toContain('abc123secret')

    expect(screen.getByRole('alert').textContent).toContain(referenceId)
    expect(screen.getByRole('button', { name: 'Copy reference' })).toBeDefined()
    // The user sees no secret and no stack trace
    expect(screen.getByRole('alert').textContent).not.toContain('abc123secret')
    expect(screen.getByRole('alert').textContent).not.toMatch(/\bat Broken\b/)
  })

  it('copies the reference ID', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { value: { writeText }, configurable: true })
    render(<ErrorFallback referenceId="ERR-ABC123" />)
    fireEvent.click(screen.getByRole('button', { name: 'Copy reference' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('ERR-ABC123'))
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeDefined()
  })

  it('shows no retry button when retrying makes no sense', () => {
    render(<ErrorFallback referenceId="ERR-1" onGoHome={vi.fn()} />)
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Go to the Dashboard' })).toBeDefined()
  })
})

describe('API client: request IDs and failed request tracking', () => {
  const originalFetch = global.fetch
  afterEach(() => {
    global.fetch = originalFetch
  })

  it('sends an X-Request-ID and keeps the backend request_id on a server error', async () => {
    const transport = useFakeTransport()
    global.fetch = vi.fn().mockResolvedValue(
      jsonResponse({ detail: 'An internal server error occurred.', request_id: 'srv-6f8c2d94' }, 500)
    )

    const error = await apiGet('/api/articles', { search: 'private words' }).catch((e) => e)
    expect(error).toBeInstanceOf(ApiError)
    expect(error.status).toBe(500)
    expect(error.requestId).toBe('srv-6f8c2d94')

    const [, options] = global.fetch.mock.calls[0]
    expect(options.headers['X-Request-ID']).toMatch(/^web-[0-9A-F]{12}$/)

    await waitFor(() => expect(transport).toHaveBeenCalledTimes(1))
    const [payload] = transport.mock.calls[0]
    expect(payload.error_code).toBe('API_HTTP_500')
    expect(payload.http_status).toBe(500)
    expect(payload.request_id).toBe('srv-6f8c2d94')
    expect(payload.api_endpoint).toBe('/api/articles')
    expect(JSON.stringify(payload)).not.toContain('private words')
  })

  it('falls back to the ID it sent when the backend gives none', async () => {
    useFakeTransport()
    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ detail: 'boom' }, 502))
    const error = await apiGet('/api/sources').catch((e) => e)
    const sentId = global.fetch.mock.calls[0][1].headers['X-Request-ID']
    expect(error.requestId).toBe(sentId)
  })

  it('reports an unreachable backend but not normal 4xx answers', async () => {
    const transport = useFakeTransport()
    global.fetch = vi.fn().mockRejectedValueOnce(new TypeError('Failed to fetch'))
    await apiGet('/api/stories').catch(() => {})
    await waitFor(() => expect(transport).toHaveBeenCalledTimes(1))
    expect(transport.mock.calls[0][0].error_code).toBe('API_UNREACHABLE')

    global.fetch = vi.fn().mockResolvedValue(jsonResponse({ detail: 'Article not found' }, 404))
    const notFound = await apiGet('/api/articles/9999').catch((e) => e)
    expect(notFound.status).toBe(404)
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(transport).toHaveBeenCalledTimes(1) // still only the first report
  })
})
