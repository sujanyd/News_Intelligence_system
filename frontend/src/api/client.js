/**
 * API Client Utility
 *
 * One place that talks to the backend. Every request goes through
 * apiRequest(), which:
 *   1. builds the full URL (with ?query=values),
 *   2. stops waiting after REQUEST_TIMEOUT_MS,
 *   3. turns every problem into an ApiError with a message people can read.
 *
 * It never hides a failure: if something goes wrong, it throws.
 */

import { API_BASE_URL, HAS_API_CONFIG, IS_SAME_ORIGIN_API, getApiEndpoint, isTrustedApiOrigin } from './config'
import { getAuthAccessToken, refreshAuthAccessToken } from './authBridge'
import { cleanRequestId, createRequestId, reportApiFailure } from '../monitoring/errorReporter'

// Give up if the backend has not answered after 10 seconds
export const REQUEST_TIMEOUT_MS = 10000

/**
 * Error thrown for any failed API request.
 * "status" is the HTTP status code (like 404), or null if the server never answered.
 * "requestId" is the X-Request-ID of the request: quote it to find the same
 * request in the backend logs and in Admin Portal → Error Monitoring.
 */
export class ApiError extends Error {
  constructor(message, status = null, { requestId = null, endpoint = null } = {}) {
    super(message)
    this.name = 'ApiError'
    this.status = status
    this.requestId = requestId
    this.endpoint = endpoint
  }
}

/**
 * Builds the full URL, adding query values like ?limit=5&offset=0.
 * Empty values (null, undefined, '') are skipped.
 */
export function buildUrl(path, query = {}) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== '') {
      params.append(key, String(value))
    }
  }
  const queryText = params.toString()
  const url = getApiEndpoint(path)
  return queryText ? `${url}?${queryText}` : url
}

/**
 * FastAPI sends errors as {"detail": "text"} or, for invalid input,
 * {"detail": [{"msg": "..."}, ...]}. This picks out readable text.
 *
 * @returns {string | null}
 */
export function readErrorDetail(body) {
  if (!body || body.detail === undefined) {
    return null
  }
  if (typeof body.detail === 'string') {
    return body.detail
  }
  if (Array.isArray(body.detail)) {
    const messages = body.detail.map((item) => item && item.msg).filter(Boolean)
    return messages.length > 0 ? messages.join(' ') : null
  }
  return null
}

/**
 * Sends one request to the backend and returns the JSON answer.
 *
 * @param {string} path - e.g. '/api/sources'
 * @param {Object} [options]
 * @param {'GET' | 'POST'} [options.method='GET']
 * @param {Object} [options.body] - Data to send as JSON (for POST)
 * @param {Object} [options.query] - Values to add after "?" in the URL
 * @param {number} [options.timeoutMs=REQUEST_TIMEOUT_MS] - How long to wait for an answer
 * @returns {Promise<any>} the parsed JSON
 * @throws {ApiError}
 */
export async function apiRequest(
  path,
  { method = 'GET', body, query, timeoutMs = REQUEST_TIMEOUT_MS, _retried = false } = {}
) {
  if (!HAS_API_CONFIG) {
    throw new ApiError(
      'The backend URL is not set. Add VITE_API_BASE_URL to frontend/.env and restart the dev server.'
    )
  }

  const targetUrl = buildUrl(path, query)
  const trustedOrigin = isTrustedApiOrigin(targetUrl)
  const accessToken = trustedOrigin ? getAuthAccessToken() : null
  // One ID per request, sent as X-Request-ID. The backend keeps it (or replaces
  // an invalid one), so the same ID appears in its logs and error records.
  const requestId = trustedOrigin ? createRequestId() : null

  // Every failure is thrown as an ApiError; server errors, timeouts and an
  // unreachable backend are also reported to Error Monitoring.
  const fail = (message, status, reason, answeredRequestId = requestId) => {
    if (reason) {
      reportApiFailure({ endpoint: targetUrl, status, requestId: answeredRequestId, method, message, reason })
    }
    return new ApiError(message, status, { requestId: answeredRequestId, endpoint: path })
  }

  const buildFetchOptions = (bearerToken, signal) => {
    const headers = {
      Accept: 'application/json',
      ...(body !== undefined ? { 'Content-Type': 'application/json' } : {}),
      ...(bearerToken ? { Authorization: `Bearer ${bearerToken}` } : {}),
      ...(requestId ? { 'X-Request-ID': requestId } : {}),
    }
    const opts = {
      method,
      headers,
      body: body !== undefined ? JSON.stringify(body) : undefined,
      signal,
    }
    if (bearerToken && trustedOrigin) {
      opts.credentials = 'include'
    }
    return opts
  }

  // Step 1: send the request (and stop waiting if it takes too long)
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  let response
  try {
    response = await fetch(targetUrl, buildFetchOptions(accessToken, controller.signal))
  } catch (error) {
    if (error.name === 'AbortError') {
      throw fail('The backend took too long to respond. Please try again.', null, 'timeout')
    }
    // fetch() fails like this when the server is off, the address is wrong, or CORS blocks it
    const targetLabel = IS_SAME_ORIGIN_API ? 'the same-origin /api proxy' : API_BASE_URL
    throw fail(
      `Could not reach the backend at ${targetLabel}. Check that it is running and allows requests from this site (CORS).`,
      null,
      'network'
    )
  } finally {
    clearTimeout(timer)
  }

  // Attempt at most ONE silent cookie+CSRF refresh on 401 when we sent a Bearer token
  if (response.status === 401 && accessToken && trustedOrigin && !_retried) {
    const refreshedToken = await refreshAuthAccessToken()
    if (refreshedToken) {
      return apiRequest(path, { method, body, query, timeoutMs, _retried: true })
    }
  }

  // Step 2: read the answer as JSON (an empty answer becomes null)
  const text = await response.text()
  let data = null
  let isValidJson = true
  if (text) {
    try {
      data = JSON.parse(text)
    } catch {
      isValidJson = false
    }
  }

  // The backend's ID for this request: from the error body, the response
  // header (readable on the same origin), or the ID we sent.
  const answeredRequestId =
    cleanRequestId(isValidJson && data && typeof data === 'object' ? data.request_id : null) ||
    cleanRequestId(response.headers?.get?.('X-Request-ID')) ||
    requestId

  // Step 3: an error status (like 404 or 500) is always an error
  if (!response.ok) {
    const detail = isValidJson ? readErrorDetail(data) : null
    // Only server errors (5xx) are reported: 4xx answers such as "not signed in"
    // or "not found" are normal answers, not faults.
    const reason = response.status >= 500 ? 'http' : null

    // FastAPI answers exactly "Not Found" when the route itself does not exist
    if (response.status === 404 && detail === 'Not Found') {
      throw fail(
        `The backend has no route ${path} (HTTP 404). It may not be built yet, or VITE_API_PREFIX may be wrong.`,
        404,
        null,
        answeredRequestId
      )
    }

    const message = detail
      ? `${detail} (HTTP ${response.status})`
      : `The backend returned an error (HTTP ${response.status}).`
    throw fail(message, response.status, reason, answeredRequestId)
  }

  if (!isValidJson) {
    throw fail('The backend sent a reply that is not valid JSON.', response.status, 'invalid_json', answeredRequestId)
  }

  return data
}

/** Shortcut for a GET request. */
export function apiGet(path, query) {
  return apiRequest(path, { query })
}

/**
 * Shortcut for a POST request with a JSON body.
 * "query" adds values to the URL, e.g. { limit: 200 } gives ?limit=200
 */
export function apiPost(path, body, { timeoutMs, query } = {}) {
  return apiRequest(path, { method: 'POST', body, query, timeoutMs })
}
