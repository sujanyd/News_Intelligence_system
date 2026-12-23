/**
 * Frontend Error Reporter
 *
 * Sends browser errors to the backend so admins can see them in the
 * Error Monitoring section of the Admin Portal.
 *
 *   POST /api/v1/telemetry/frontend-errors   (see docs/error-monitoring/API_CONTRACT.md)
 *
 * What it reports:
 *   - a page that crashed while drawing (React Error Boundary)
 *   - a JavaScript error nobody caught ("error" event)
 *   - a Promise that failed and nobody caught ("unhandledrejection" event)
 *   - a failed backend request (server error, timeout, backend unreachable)
 *
 * Safety rules (kept simple on purpose):
 *   1. It NEVER sends passwords, tokens, cookies, emails, notes or form contents.
 *      Messages are cleaned by sanitizeText() before they leave the browser,
 *      and the backend cleans them a second time.
 *   2. It NEVER reports its own failures (no endless loop of error reports).
 *   3. It sends the same error at most once a minute, and at most
 *      MAX_REPORTS_PER_MINUTE reports in total, so a broken page cannot flood
 *      the backend.
 *   4. It is switched off in tests and in mock mode, so no made-up data is sent.
 */

import { API_BASE_URL, getApiEndpoint } from '../api/config'

// Reports can only be sent when the backend address is set
const HAS_API_CONFIG = Boolean(API_BASE_URL)
import { version as PACKAGE_VERSION } from '../../package.json'

export const TELEMETRY_PATH = '/api/v1/telemetry/frontend-errors'

// The app version shown as "release" in the monitoring dashboard.
// VITE_APP_RELEASE can override it at build time (for example a git tag).
export const APP_RELEASE = (import.meta.env.VITE_APP_RELEASE || PACKAGE_VERSION || 'unknown').slice(0, 64)

// Limits from the API contract (the backend rejects anything longer)
const MAX_MESSAGE = 1000
const MAX_STACK = 6000 // contract allows 8000; we keep a margin for the 16 KB body limit
const MAX_COMPONENT_STACK = 3000
const MAX_BODY_BYTES = 15000 // contract limit is 16,384 bytes

const SAME_ERROR_WAIT_MS = 60 * 1000
const MAX_REPORTS_PER_MINUTE = 10

const isTestMode = import.meta.env.MODE === 'test'
const isMockMode = import.meta.env.VITE_USE_MOCK_DATA === 'true'

// ---------------------------------------------------------------------------
// Reporter state (one per browser tab)
// ---------------------------------------------------------------------------

const state = {
  enabled: HAS_API_CONFIG && !isTestMode && !isMockMode,
  transport: sendWithFetch,
  isSending: false, // recursion guard: true while a report is being built or sent
  lastSentAt: new Map(), // error key -> time it was last sent
  sentTimes: [], // times of recent reports (for the per-minute limit)
  listenersInstalled: false,
}

/**
 * Turns reporting on/off or swaps how reports are sent (used by tests).
 *
 * @param {Object} options
 * @param {boolean} [options.enabled]
 * @param {(payload: Object, referenceId: string) => Promise<any>} [options.transport]
 */
export function configureErrorReporter({ enabled, transport } = {}) {
  if (typeof enabled === 'boolean') state.enabled = enabled
  if (typeof transport === 'function') state.transport = transport
}

/** Forgets everything that was sent (tests only). */
export function resetErrorReporter() {
  state.enabled = HAS_API_CONFIG && !isTestMode && !isMockMode
  state.transport = sendWithFetch
  state.isSending = false
  state.lastSentAt.clear()
  state.sentTimes = []
}

// ---------------------------------------------------------------------------
// Small helpers
// ---------------------------------------------------------------------------

/**
 * Makes an ID that people can quote, e.g. "ERR-3F9A1C02B7D4".
 * The backend accepts IDs matching ^[A-Za-z0-9._-]{1,64}$.
 */
export function createReferenceId(prefix = 'ERR') {
  let hex = ''
  try {
    const bytes = new Uint8Array(6)
    globalThis.crypto.getRandomValues(bytes)
    hex = Array.from(bytes, (b) => b.toString(16).padStart(2, '0')).join('')
  } catch {
    hex = Math.random().toString(16).slice(2, 14).padEnd(12, '0')
  }
  return `${prefix}-${hex.toUpperCase()}`
}

/** A fresh ID for the X-Request-ID header of one backend request. */
export function createRequestId() {
  return createReferenceId('web')
}

const REQUEST_ID_PATTERN = /^[A-Za-z0-9._-]{1,64}$/

/** Keeps a request ID only if it has the shape the backend accepts. */
export function cleanRequestId(value) {
  return typeof value === 'string' && REQUEST_ID_PATTERN.test(value) ? value : null
}

function cut(text, max) {
  if (typeof text !== 'string') return undefined
  return text.length > max ? `${text.slice(0, max - 1)}…` : text
}

// Patterns for secrets and personal data. Order matters: tokens first.
const REDACTIONS = [
  // JSON Web Tokens (three base64 parts starting with "eyJ")
  [/eyJ[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}\.[A-Za-z0-9_-]{5,}/g, '[REDACTED_TOKEN]'],
  // "Bearer abc..." / "Basic abc..."
  [/\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+/gi, '$1 [REDACTED]'],
  // password=..., token: ..., api_key=..., secret=..., cookie=..., csrf=...
  [
    /\b(password|passwd|pwd|pass|token|access_token|refresh_token|secret|api[_-]?key|authorization|cookie|csrf[_-]?token|session[_-]?id|totp|otp|code)\b(\s*["']?\s*[:=]\s*["']?)[^\s"'&,;}]+/gi,
    '$1$2[REDACTED]',
  ],
  // e-mail addresses
  [/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, '[REDACTED_EMAIL]'],
  // database / service URLs with a password: scheme://user:password@host
  [/([a-z][a-z0-9+.-]*:\/\/[^:/\s]+:)[^@/\s]+@/gi, '$1[REDACTED]@'],
]

/**
 * Removes secrets and personal data from a piece of text.
 *
 * @param {unknown} value
 * @returns {string}
 */
export function sanitizeText(value) {
  if (value === null || value === undefined) return ''
  let text = String(value)
  for (const [pattern, replacement] of REDACTIONS) {
    text = text.replace(pattern, replacement)
  }
  return text
}

/**
 * The page the user is on, without anything after "?" (search words,
 * article IDs and similar stay private). Example: "/#/articles".
 */
export function currentRoute() {
  try {
    const { pathname, hash } = window.location
    const cleanHash = (hash || '').split('?')[0]
    return cut(`${pathname}${cleanHash}`, 512)
  } catch {
    return undefined
  }
}

/** "/api/v1/articles?search=x" -> "/api/v1/articles" (the path only). */
export function endpointPath(url) {
  if (!url || typeof url !== 'string') return undefined
  try {
    const parsed = new URL(url, 'http://placeholder.local')
    return cut(parsed.pathname, 512)
  } catch {
    return cut(url.split('?')[0], 512)
  }
}

/**
 * Finds where an error happened from the first line of its stack trace.
 * Works for Chrome ("at fn (file:12:5)") and Firefox/Safari ("fn@file:12:5").
 *
 * @param {string} [stack]
 * @returns {{ functionName?: string, sourceFile?: string, lineNumber?: number }}
 */
export function parseStackLocation(stack) {
  if (typeof stack !== 'string') return {}
  const lines = stack.split('\n')
  for (const line of lines) {
    const chrome = line.match(/^\s*at\s+(?:(.+?)\s+\()?(.+?):(\d+):\d+\)?\s*$/)
    const firefox = line.match(/^\s*(.*?)@(.+?):(\d+):\d+\s*$/)
    const match = chrome || firefox
    if (!match) continue
    const [, functionName, file, lineText] = match
    const lineNumber = Number(lineText)
    return {
      functionName: functionName ? cut(functionName.trim(), 255) : undefined,
      sourceFile: cut(cleanSourceFile(file), 512),
      lineNumber: lineNumber >= 1 && lineNumber <= 1_000_000 ? lineNumber : undefined,
    }
  }
  return {}
}

// "http://localhost:5173/src/pages/Articles.jsx?t=123" -> "src/pages/Articles.jsx"
function cleanSourceFile(file) {
  try {
    const parsed = new URL(file)
    return parsed.pathname.replace(/^\/+/, '')
  } catch {
    return String(file).split('?')[0]
  }
}

function browserInfo() {
  try {
    return cut(navigator.userAgent, 255)
  } catch {
    return undefined
  }
}

function viewport() {
  try {
    return `${window.innerWidth}x${window.innerHeight}`
  } catch {
    return undefined
  }
}

/** Removes empty fields so the backend only gets what we know. */
function dropEmpty(object) {
  const result = {}
  for (const [key, value] of Object.entries(object)) {
    if (value !== undefined && value !== null && value !== '') result[key] = value
  }
  return result
}

// ---------------------------------------------------------------------------
// Building the report
// ---------------------------------------------------------------------------

/**
 * Builds the JSON body for POST /telemetry/frontend-errors.
 * Only the fields the API contract allows are included (the backend
 * rejects unknown fields).
 */
export function buildPayload(error, details = {}) {
  const rawMessage =
    details.message ||
    (error && typeof error === 'object' && 'message' in error ? error.message : error) ||
    'Unknown error'
  const exceptionType =
    details.exceptionType ||
    (error && typeof error === 'object' && error.name ? error.name : 'FrontendError')
  const stack = error && typeof error === 'object' && typeof error.stack === 'string' ? error.stack : undefined
  const location = parseStackLocation(stack)

  const payload = dropEmpty({
    message: cut(sanitizeText(rawMessage), MAX_MESSAGE) || 'Unknown error',
    exception_type: cut(sanitizeText(exceptionType), 150),
    error_code: cut(details.errorCode, 100),
    severity: details.severity || 'error',
    source_file: details.sourceFile || location.sourceFile,
    function_name: cut(details.componentName, 255) || location.functionName,
    line_number: location.lineNumber,
    stack_trace: cut(sanitizeText(stack), MAX_STACK),
    route: currentRoute(),
    component_stack: cut(sanitizeText(details.componentStack), MAX_COMPONENT_STACK),
    request_id: cleanRequestId(details.requestId) || undefined,
    release: APP_RELEASE,
    browser_info: browserInfo(),
    http_status:
      Number.isInteger(details.httpStatus) && details.httpStatus >= 100 && details.httpStatus <= 599
        ? details.httpStatus
        : undefined,
    api_endpoint: endpointPath(details.apiEndpoint),
    metadata: dropEmpty({
      kind: details.kind,
      component: cut(details.componentName, 120),
      viewport: viewport(),
      http_method: details.method,
    }),
  })

  // Keep the whole body under the backend's 16 KB limit
  if (JSON.stringify(payload).length > MAX_BODY_BYTES) {
    delete payload.component_stack
    if (payload.stack_trace) payload.stack_trace = cut(payload.stack_trace, 2000)
  }
  return payload
}

// ---------------------------------------------------------------------------
// Sending the report
// ---------------------------------------------------------------------------

/**
 * Default transport: a plain fetch() that is NOT the shared API client, so a
 * failing report can never trigger another report.
 * - no Authorization header and no cookies: reports never carry login data
 * - keepalive: the report still goes out if the user is leaving the page
 */
async function sendWithFetch(payload, referenceId) {
  const response = await fetch(getApiEndpoint(TELEMETRY_PATH), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Request-ID': referenceId },
    body: JSON.stringify(payload),
    credentials: 'omit',
    keepalive: true,
  })
  return response.ok ? response.json().catch(() => null) : null
}

function isAllowedNow(key) {
  const now = Date.now()
  const last = state.lastSentAt.get(key)
  if (last && now - last < SAME_ERROR_WAIT_MS) return false
  state.sentTimes = state.sentTimes.filter((time) => now - time < 60 * 1000)
  if (state.sentTimes.length >= MAX_REPORTS_PER_MINUTE) return false
  state.lastSentAt.set(key, now)
  state.sentTimes.push(now)
  return true
}

/**
 * Reports one error. Returns the reference ID to show to the user
 * (it is also sent as "request_id", so an admin can search for it).
 * Never throws.
 *
 * @param {unknown} error
 * @param {Object} [details]
 * @param {string} [details.kind] - 'render' | 'runtime' | 'promise' | 'api'
 * @param {string} [details.componentName]
 * @param {string} [details.componentStack]
 * @param {string} [details.errorCode]
 * @param {'debug'|'info'|'warning'|'error'|'critical'} [details.severity]
 * @param {number} [details.httpStatus]
 * @param {string} [details.requestId] - backend X-Request-ID, if any
 * @param {string} [details.apiEndpoint]
 * @param {string} [details.method]
 * @param {string} [details.message]
 * @returns {string} reference ID
 */
export function reportError(error, details = {}) {
  const referenceId = cleanRequestId(details.requestId) || createReferenceId()
  if (!state.enabled || state.isSending) return referenceId

  state.isSending = true
  try {
    const payload = buildPayload(error, { ...details, requestId: referenceId })
    const key = `${details.kind || 'error'}|${payload.message}|${payload.source_file || ''}|${payload.api_endpoint || ''}`
    if (isAllowedNow(key)) {
      Promise.resolve()
        .then(() => state.transport(payload, referenceId))
        .catch(() => {
          // A report that fails is dropped on purpose: reporting it would loop.
        })
    }
  } catch {
    // Building the report failed: ignore, never break the page because of monitoring
  } finally {
    state.isSending = false
  }
  return referenceId
}

/** A component crashed while drawing (called by ErrorBoundary). */
export function reportRenderError(error, { componentStack, componentName } = {}) {
  return reportError(error, {
    kind: 'render',
    errorCode: 'REACT_RENDER_ERROR',
    severity: 'error',
    componentStack,
    componentName,
  })
}

/**
 * A backend request failed (called by the API client).
 *
 * @param {Object} failure
 * @param {string} failure.endpoint - URL or path that was called
 * @param {number | null} failure.status - HTTP status, or null if no answer
 * @param {string} [failure.requestId] - X-Request-ID of the request
 * @param {string} [failure.method]
 * @param {string} failure.message
 * @param {'timeout'|'network'|'http'|'invalid_json'} failure.reason
 */
export function reportApiFailure({ endpoint, status = null, requestId, method, message, reason }) {
  // Never report a failure of the telemetry endpoint itself
  if (endpoint && String(endpoint).includes('/telemetry/')) return cleanRequestId(requestId) || null

  const errorCodes = { timeout: 'API_TIMEOUT', network: 'API_UNREACHABLE', invalid_json: 'API_INVALID_JSON' }
  const errorCode = errorCodes[reason] || `API_HTTP_${status}`
  return reportError(
    { name: 'ApiError', message },
    {
      kind: 'api',
      errorCode,
      severity: status >= 500 ? 'error' : 'warning',
      httpStatus: status ?? undefined,
      requestId,
      apiEndpoint: endpoint,
      method,
    }
  )
}

// ---------------------------------------------------------------------------
// Global listeners
// ---------------------------------------------------------------------------

function handleWindowError(event) {
  // A failed <img> or <script> download has no "error" object: not a code error
  if (!event || (!event.error && !event.message)) return
  reportError(event.error || { name: 'Error', message: event.message }, {
    kind: 'runtime',
    errorCode: 'JS_RUNTIME_ERROR',
    sourceFile: event.filename ? cut(cleanSourceFile(event.filename), 512) : undefined,
  })
}

function handleRejection(event) {
  const reason = event ? event.reason : undefined
  const error =
    reason instanceof Error
      ? reason
      : { name: 'UnhandledRejection', message: typeof reason === 'string' ? reason : 'A Promise failed without a reason' }
  reportError(error, { kind: 'promise', errorCode: 'UNHANDLED_REJECTION' })
}

/**
 * Starts listening for uncaught errors and failed Promises.
 * Safe to call more than once. Returns a function that stops listening.
 */
export function installGlobalErrorListeners(target = typeof window !== 'undefined' ? window : null) {
  if (!target || state.listenersInstalled) return () => {}
  target.addEventListener('error', handleWindowError)
  target.addEventListener('unhandledrejection', handleRejection)
  state.listenersInstalled = true
  return () => {
    target.removeEventListener('error', handleWindowError)
    target.removeEventListener('unhandledrejection', handleRejection)
    state.listenersInstalled = false
  }
}
