/**
 * Error Monitoring API (Admin)
 *
 * Talks to Person A's admin endpoints under /api/v1/admin/errors.
 * The exact shapes are in docs/error-monitoring/API_CONTRACT.md.
 *
 * Every call goes through authFetch from AuthContext, so it reuses the
 * existing login: the access token stays in memory, and an expired token is
 * refreshed once with the HttpOnly cookie + CSRF header before giving up.
 *
 * The backend decides who may see this data (ADMIN role + verified MFA).
 * Hiding the page in the frontend is only a convenience, not the security.
 */

import { ApiError, readErrorDetail } from './client'
import { createRequestId, reportApiFailure } from '../monitoring/errorReporter'

export const ERRORS_BASE_PATH = '/api/v1/admin/errors'

// ----- Values the backend accepts (section 2 of the contract) -----

export const SEVERITIES = ['critical', 'error', 'warning', 'info', 'debug']

export const STATUSES = ['open', 'acknowledged', 'investigating', 'resolved', 'reopened', 'ignored']

export const SERVICES = [
  'api',
  'frontend',
  'rss_ingestion',
  'scheduler',
  'content_extraction',
  'database',
  'qdrant',
  'embeddings',
  'matching',
  'stories_events',
  'nlp',
  'llm',
  'ai_detection',
  'political_signals',
  'comparison',
  'reporting',
  'auth',
  'google_oauth',
  'email',
  'unknown',
]

export const SORT_FIELDS = ['last_seen_at', 'first_seen_at', 'occurrence_count', 'severity']

/** "rss_ingestion" -> "Rss ingestion" (labels for people). */
export function toLabel(value) {
  if (!value) return '—'
  const text = String(value).replace(/_/g, ' ')
  return text.charAt(0).toUpperCase() + text.slice(1)
}

/** Builds "?a=1&b=2", skipping empty values. */
export function toQueryString(query = {}) {
  const params = new URLSearchParams()
  for (const [key, value] of Object.entries(query)) {
    if (value !== null && value !== undefined && value !== '') params.append(key, String(value))
  }
  const text = params.toString()
  return text ? `?${text}` : ''
}

// Plain-language messages for the answers an admin page can get
function messageForStatus(status, detail) {
  if (status === 401) return 'Your session has expired. Please sign in again.'
  if (status === 403) return 'Administrator access with verified MFA is required to view error monitoring.'
  if (status === 404) return detail || 'This error issue no longer exists.'
  if (status === 429) return 'Too many requests. Please wait a moment and try again.'
  if (status >= 500) return `The backend could not load error monitoring data (HTTP ${status}).`
  return detail ? `${detail} (HTTP ${status})` : `The backend returned an error (HTTP ${status}).`
}

/**
 * Creates the API functions for one signed-in admin.
 *
 * @param {(url: string, options?: RequestInit) => Promise<Response>} authFetch - from useAuth()
 */
export function createErrorMonitoringApi(authFetch) {
  /**
   * Sends one request and returns the parsed answer.
   * Throws ApiError (with .status and .requestId) on any failure.
   */
  async function request(path, { method = 'GET', query, body, asText = false } = {}) {
    const url = `${ERRORS_BASE_PATH}${path}${toQueryString(query)}`
    const requestId = createRequestId()
    const headers = { Accept: asText ? '*/*' : 'application/json', 'X-Request-ID': requestId }
    if (body !== undefined) headers['Content-Type'] = 'application/json'

    let response
    try {
      response = await authFetch(url, {
        method,
        headers,
        body: body !== undefined ? JSON.stringify(body) : undefined,
      })
    } catch {
      const message = 'Could not reach the backend. Check that it is running.'
      reportApiFailure({ endpoint: url, status: null, requestId, method, message, reason: 'network' })
      throw new ApiError(message, null, { requestId, endpoint: url })
    }

    const text = await response.text()
    let data = null
    if (text && !asText) {
      try {
        data = JSON.parse(text)
      } catch {
        data = null
      }
    }

    const answeredRequestId = (data && data.request_id) || response.headers?.get?.('X-Request-ID') || requestId

    if (!response.ok) {
      const message = messageForStatus(response.status, readErrorDetail(data))
      if (response.status >= 500) {
        reportApiFailure({
          endpoint: url,
          status: response.status,
          requestId: answeredRequestId,
          method,
          message,
          reason: 'http',
        })
      }
      throw new ApiError(message, response.status, { requestId: answeredRequestId, endpoint: url })
    }

    if (asText) return { text, contentType: response.headers?.get?.('Content-Type') || '' }
    if (text && data === null) {
      throw new ApiError('The backend sent a reply that is not valid JSON.', response.status, {
        requestId: answeredRequestId,
        endpoint: url,
      })
    }
    return data
  }

  return {
    /** 4.1 KPIs for the last `hours` hours. */
    getSummary: (hours = 24) => request('/summary', { query: { hours } }),

    /** 4.2 Error counts per hour or day. */
    getTrends: ({ hours = 24, bucket = 'hour', service, severity } = {}) =>
      request('/trends', { query: { hours, bucket, service, severity } }),

    /** 4.3 Errors per service. */
    getServices: (hours = 24) => request('/services', { query: { hours } }),

    /** 4.4 Paginated, filtered list of grouped issues. */
    listIssues: ({ status, severity, service, search, release, sortBy, sortOrder, skip = 0, limit = 25 } = {}) =>
      request('/issues', {
        query: {
          status,
          severity,
          service,
          search: search ? search.trim().slice(0, 120) : undefined,
          release: release ? release.trim().slice(0, 64) : undefined,
          sort_by: sortBy,
          sort_order: sortOrder,
          skip,
          limit,
        },
      }),

    /** 4.5 One issue with stack trace and status/note history. */
    getIssue: (issueId) => request(`/issues/${encodeURIComponent(issueId)}`),

    /** 4.6 Individual occurrences of one issue. */
    listOccurrences: (issueId, { skip = 0, limit = 10, requestId } = {}) =>
      request(`/issues/${encodeURIComponent(issueId)}/occurrences`, {
        query: { skip, limit, request_id: requestId },
      }),

    /** 4.7 Change the workflow status, with an optional note. */
    updateStatus: (issueId, status, note) =>
      request(`/issues/${encodeURIComponent(issueId)}/status`, {
        method: 'PATCH',
        body: note && note.trim() ? { status, note: note.trim() } : { status },
      }),

    /** 4.8 Add an investigation note without changing the status. */
    addNote: (issueId, note) =>
      request(`/issues/${encodeURIComponent(issueId)}/notes`, { method: 'POST', body: { note: note.trim() } }),

    /**
     * 4.9 Sanitized export as JSON or Markdown, made by the backend.
     * Returns { text, fileName, mimeType } ready to save.
     */
    exportErrors: async ({ format = 'json', status, severity, service, issueId, limit } = {}) => {
      const { text } = await request('/export', {
        query: { format, status, severity, service, issue_id: issueId, limit },
        asText: true,
      })
      const extension = format === 'markdown' ? 'md' : 'json'
      const name = issueId ? `parallax-error-issue-${issueId}` : 'parallax-errors-export'
      return {
        text,
        fileName: `${name}.${extension}`,
        mimeType: format === 'markdown' ? 'text/markdown' : 'application/json',
      }
    },

    /** 4.10 Health of the monitoring pipeline and its dependencies. */
    getHealth: () => request('/health'),
  }
}
