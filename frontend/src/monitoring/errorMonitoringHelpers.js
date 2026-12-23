/**
 * Small pure helpers for the Error Monitoring section.
 * Kept out of the component files so React fast refresh keeps working,
 * and so they are easy to test on their own.
 */

// Badge colour for each severity and status
export const SEVERITY_VARIANT = {
  critical: 'danger',
  error: 'danger',
  warning: 'warning',
  info: 'info',
  debug: 'neutral',
}

export const STATUS_VARIANT = {
  open: 'danger',
  reopened: 'danger',
  acknowledged: 'warning',
  investigating: 'info',
  resolved: 'success',
  ignored: 'neutral',
}

// Statuses that still need work
export const UNRESOLVED_STATUSES = ['open', 'acknowledged', 'investigating', 'reopened']

/**
 * Works out the overview numbers from the backend's answers.
 * Only real backend numbers are used; anything the backend does not send
 * stays null and is shown as "Not available".
 */
export function computeOverview(summary, services) {
  if (!summary) return null
  const statusCounts = summary.status_breakdown || {}
  const hasStatusCounts = UNRESOLVED_STATUSES.some((status) => typeof statusCounts[status] === 'number')
  const unresolved = hasStatusCounts
    ? UNRESOLVED_STATUSES.reduce((sum, status) => sum + (statusCounts[status] || 0), 0)
    : (summary.open_issues ?? 0) + (summary.reopened_issues ?? 0)

  const serviceRows = Array.isArray(services?.services) ? services.services : []
  const topService =
    [...serviceRows]
      .filter((row) => (row.occurrences_in_window || 0) > 0)
      .sort((a, b) => b.occurrences_in_window - a.occurrences_in_window)[0] || null

  const hours = summary.window_hours || 24
  const occurrences = summary.occurrences_in_window ?? null
  return {
    occurrences,
    uniqueIssues: summary.total_issues ?? null,
    critical: summary.critical_open_issues ?? null,
    unresolved,
    resolved: summary.resolved_issues ?? null,
    topService,
    perHour: occurrences === null ? null : Math.round((occurrences / hours) * 10) / 10,
    hours,
  }
}

/**
 * Keeps only the issues last seen between two dates (inclusive).
 * The backend has no date filter yet, so this works on the page that is shown.
 *
 * @param {Array<{ last_seen_at: string }>} issues
 * @param {string} dateFrom - "YYYY-MM-DD" or ""
 * @param {string} dateTo - "YYYY-MM-DD" or ""
 */
export function filterByLastSeen(issues, dateFrom, dateTo) {
  if (!dateFrom && !dateTo) return issues
  const from = dateFrom ? new Date(`${dateFrom}T00:00:00`).getTime() : -Infinity
  const to = dateTo ? new Date(`${dateTo}T23:59:59.999`).getTime() : Infinity
  return issues.filter((issue) => {
    const seen = new Date(issue.last_seen_at).getTime()
    return Number.isFinite(seen) && seen >= from && seen <= to
  })
}

// Keys in an occurrence's context that point to an article, job, feed, etc.
const RELATED_KEY = /(article|job|run|event|story|feed|source|comparison|report)/i

/** Pulls "related record" fields (article_id, job_id, feed_name…) out of the context. */
export function findRelatedRecords(context) {
  if (!context || typeof context !== 'object') return []
  return Object.entries(context)
    .filter(([key, value]) => RELATED_KEY.test(key) && value !== null && typeof value !== 'object')
    .map(([key, value]) => ({ key, value: String(value) }))
}

/**
 * Plain-text summary of one issue, ready to paste into a ticket or to give
 * another coding assistant. Uses only the backend's already-cleaned fields
 * and leaves out who changed what (people's e-mail addresses).
 */
export function buildDiagnosticSummary(issue) {
  const occurrence = issue.latest_occurrence || {}
  const lines = [
    `# Parallax error issue #${issue.id}`,
    '',
    `- Title: ${issue.title || issue.sanitized_message || 'n/a'}`,
    `- Severity: ${issue.severity} · Status: ${issue.status} · Service: ${issue.service}`,
    `- Error code: ${issue.error_code || 'n/a'} · Exception: ${issue.exception_type || 'n/a'}`,
    `- Location: ${issue.source_file || 'n/a'}${issue.line_number ? `:${issue.line_number}` : ''} in ${issue.function_name || 'n/a'}`,
    `- Release: ${issue.release || 'n/a'} · Environment: ${issue.environment || 'n/a'}`,
    `- Occurrences: ${issue.occurrence_count} (reopened ${issue.reopened_count ?? 0} times)`,
    `- First seen: ${issue.first_seen_at} · Last seen: ${issue.last_seen_at}`,
    `- Last request ID: ${issue.last_request_id || 'n/a'}`,
    `- Fingerprint: ${issue.fingerprint || 'n/a'}`,
  ]
  if (occurrence.http_method || occurrence.http_path) {
    lines.push(
      `- Last request: ${occurrence.http_method || ''} ${occurrence.http_path || ''} → HTTP ${occurrence.http_status ?? 'n/a'}`
    )
  }
  const stack = issue.latest_stack_trace || occurrence.stack_trace
  if (stack) lines.push('', '## Stack trace (sanitized)', '```', stack, '```')
  const notes = (issue.status_history || []).filter((entry) => entry.note)
  if (notes.length > 0) {
    lines.push('', '## Notes')
    for (const entry of notes) lines.push(`- ${entry.created_at} [${entry.from_status} → ${entry.to_status}] ${entry.note}`)
  }
  return lines.join('\n')
}
