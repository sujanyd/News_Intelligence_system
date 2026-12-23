import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import Card from '../Card'
import MetricCard from '../MetricCard'
import AlertMessage from '../AlertMessage'
import LoadingState from '../LoadingState'
import StatusBadge from '../StatusBadge'
import { BreakdownBars, ErrorTrendChart, IssueList } from './ErrorCharts'
import ErrorIssueTable from './ErrorIssueTable'
import ErrorIssueDetails from './ErrorIssueDetails'
import { createErrorMonitoringApi, SEVERITIES, STATUSES, toLabel } from '../../api/errorMonitoringApi'
import { DEFAULT_POLL_SECONDS, usePolling } from '../../monitoring/usePolling'
import { formatDate } from '../../utils/formatDate'
import { computeOverview, SEVERITY_VARIANT, UNRESOLVED_STATUSES } from '../../monitoring/errorMonitoringHelpers'

// Time windows the backend accepts (hours: 1..720)
const WINDOWS = [
  { hours: 24, label: 'Last 24 hours', bucket: 'hour' },
  { hours: 168, label: 'Last 7 days', bucket: 'day' },
  { hours: 720, label: 'Last 30 days', bucket: 'day' },
]

const POLL_CHOICES = [
  { seconds: 15, label: 'Every 15 s' },
  { seconds: 30, label: 'Every 30 s' },
  { seconds: 60, label: 'Every minute' },
  { seconds: 0, label: 'Off' },
]

/**
 * ErrorMonitoringPanel Component
 *
 * The "Error Monitoring" section of the Admin Portal:
 *   1. overview cards (totals, critical, unresolved, resolved, top service, rate)
 *   2. charts (errors over time, by severity, by service) and two short lists
 *      (most frequent, most recent)
 *   3. the searchable issue table, and a details panel for one issue
 *
 * It refreshes itself every few seconds (polling), pauses while the tab is
 * hidden, slows down when the backend is unreachable, and stops when the
 * session has expired.
 *
 * @param {Object} props
 * @param {(url: string, options?: RequestInit) => Promise<Response>} props.authFetch - from useAuth()
 * @param {() => void} [props.onSignIn] - opens the sign-in page
 */
export function ErrorMonitoringPanel({ authFetch, onSignIn }) {
  const api = useMemo(() => createErrorMonitoringApi(authFetch), [authFetch])

  const [windowHours, setWindowHours] = useState(24)
  const [pollSeconds, setPollSeconds] = useState(DEFAULT_POLL_SECONDS)
  const [overview, setOverview] = useState({ summary: null, services: null, trends: null, recent: null, health: null })
  const [overviewErrors, setOverviewErrors] = useState({})
  const [isFirstLoad, setIsFirstLoad] = useState(true)
  const [lastUpdated, setLastUpdated] = useState(null)
  const [isRefreshing, setIsRefreshing] = useState(false)
  const [authProblem, setAuthProblem] = useState(null) // ApiError with status 401 or 403
  const [connectionProblem, setConnectionProblem] = useState(null)
  const [tableRefresh, setTableRefresh] = useState(0)
  const [selectedIssueId, setSelectedIssueId] = useState(null)
  const detailsRef = useRef(null)

  const windowChoice = WINDOWS.find((choice) => choice.hours === windowHours) || WINDOWS[0]

  const handleAuthError = useCallback((error) => {
    setAuthProblem((current) => current || error)
  }, [])

  /** Asks the backend for every overview part at once (no state is changed here). */
  const fetchOverview = useCallback(
    () =>
      Promise.allSettled([
        api.getSummary(windowChoice.hours),
        api.getServices(windowChoice.hours),
        api.getTrends({ hours: windowChoice.hours, bucket: windowChoice.bucket }),
        api.listIssues({ sortBy: 'last_seen_at', sortOrder: 'desc', limit: 5 }),
        api.getHealth(),
      ]),
    [api, windowChoice.hours, windowChoice.bucket]
  )

  /**
   * Stores the answers. Parts that failed keep their last good value and show
   * their own error. Returns false when the backend could not be reached.
   */
  const applyOverview = useCallback(
    (results) => {
      const names = ['summary', 'services', 'trends', 'recent', 'health']
      const next = {}
      const errors = {}
      results.forEach((result, index) => {
        if (result.status === 'fulfilled') next[names[index]] = result.value
        else errors[names[index]] = result.reason
      })
      setOverview((current) => ({ ...current, ...next }))
      setOverviewErrors(errors)
      setIsFirstLoad(false)

      const failures = Object.values(errors)
      const authFailure = failures.find((error) => error?.status === 401 || error?.status === 403)
      if (authFailure) {
        handleAuthError(authFailure)
        return false
      }
      const unreachable =
        failures.length > 0 && failures.every((error) => error?.status === null || error?.status === undefined)
      setConnectionProblem(unreachable ? failures[0] : null)
      if (failures.length < names.length) setLastUpdated(new Date())
      return !unreachable
    },
    [handleAuthError]
  )

  const loadOverview = useCallback(() => fetchOverview().then(applyOverview), [fetchOverview, applyOverview])

  // First load, and again when the time window changes
  useEffect(() => {
    fetchOverview().then(applyOverview)
  }, [fetchOverview, applyOverview])

  // Near-real-time updates
  const refreshAll = useCallback(async () => {
    const worked = await loadOverview()
    setTableRefresh((count) => count + 1)
    return worked
  }, [loadOverview])
  usePolling(refreshAll, { intervalMs: pollSeconds * 1000, enabled: !authProblem && pollSeconds > 0 })

  // "Refresh now" button: shows "Refreshing…" until both parts have answered
  async function handleRefreshClick() {
    setIsRefreshing(true)
    try {
      await refreshAll()
    } finally {
      setIsRefreshing(false)
    }
  }

  function openIssue(issueId) {
    setSelectedIssueId(issueId)
    // Bring the details into view (on phones they are below the table)
    setTimeout(() => detailsRef.current?.scrollIntoView?.({ behavior: 'smooth', block: 'start' }), 0)
  }

  const handleIssueChanged = useCallback(() => {
    loadOverview()
    setTableRefresh((count) => count + 1)
  }, [loadOverview])

  // ----- Session expired or not allowed: stop and explain -----
  if (authProblem) {
    const expired = authProblem.status === 401
    return (
      <Card title="Error Monitoring" subtitle={expired ? 'Session expired' : 'Access denied'}>
        <AlertMessage
          type="warning"
          title={expired ? 'Please sign in again.' : 'Not allowed.'}
          message={authProblem.message}
        />
        <p className="em-muted">Live updates have stopped. Nothing is shown until the backend confirms your access.</p>
        <div className="hero-actions">
          {onSignIn && (
            <button type="button" className="btn btn-primary btn-sm" onClick={onSignIn}>
              Sign in
            </button>
          )}
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() => {
              setAuthProblem(null)
              loadOverview()
            }}
          >
            Try again
          </button>
        </div>
      </Card>
    )
  }

  const numbers = computeOverview(overview.summary, overview.services)
  const summary = overview.summary
  const severityRows = SEVERITIES.map((severity) => ({
    key: severity,
    label: toLabel(severity),
    value: summary?.severity_breakdown?.[severity] || 0,
    variant: SEVERITY_VARIANT[severity],
  }))
  const statusRows = STATUSES.map((status) => ({
    key: status,
    label: toLabel(status),
    value: summary?.status_breakdown?.[status] || 0,
    variant: UNRESOLVED_STATUSES.includes(status) ? 'warning' : status === 'resolved' ? 'success' : 'neutral',
  }))
  const serviceRows = (overview.services?.services || []).map((row) => ({
    key: row.service,
    label: toLabel(row.service),
    value: row.occurrences_in_window || 0,
    variant: row.critical_open_issues > 0 ? 'danger' : 'info',
  }))
  const health = overview.health
  const pipeline = health?.components?.error_pipeline

  return (
    <div className="em-panel">
      <div className="em-controls">
        <div className="em-filter">
          <label className="form-label" htmlFor="em-window">Time window</label>
          <select id="em-window" className="form-input" value={windowHours} onChange={(event) => setWindowHours(Number(event.target.value))}>
            {WINDOWS.map((choice) => (
              <option key={choice.hours} value={choice.hours}>{choice.label}</option>
            ))}
          </select>
        </div>
        <div className="em-filter">
          <label className="form-label" htmlFor="em-poll">Auto-refresh</label>
          <select id="em-poll" className="form-input" value={pollSeconds} onChange={(event) => setPollSeconds(Number(event.target.value))}>
            {POLL_CHOICES.map((choice) => (
              <option key={choice.seconds} value={choice.seconds}>{choice.label}</option>
            ))}
          </select>
        </div>
        <div className="em-refresh">
          <button type="button" className="btn btn-secondary btn-sm" onClick={handleRefreshClick} disabled={isRefreshing}>
            {isRefreshing ? 'Refreshing…' : 'Refresh now'}
          </button>
          <span className="em-muted em-small" aria-live="polite">
            {lastUpdated ? `Updated ${lastUpdated.toLocaleTimeString()}` : 'Not loaded yet'}
            {pollSeconds > 0 ? ' · pauses while this tab is hidden' : ' · auto-refresh off'}
          </span>
        </div>
      </div>

      {connectionProblem && (
        <AlertMessage
          type="warning"
          title="Backend unreachable:"
          message={`${connectionProblem.message} The last loaded numbers stay on screen; updates retry less often until it answers.`}
          onRetry={refreshAll}
        />
      )}

      {isFirstLoad ? (
        <LoadingState message="Loading error monitoring data…" />
      ) : (
        <>
          {overviewErrors.summary && !connectionProblem && (
            <AlertMessage type="error" title="Summary unavailable:" message={overviewErrors.summary.message} onRetry={loadOverview} />
          )}

          <div className="em-cards">
            <MetricCard title="Total error occurrences" value={numbers?.occurrences ?? '—'} subtitle={windowChoice.label} isPlaceholder={numbers?.occurrences == null} accent="pink" />
            <MetricCard title="Unique error issues" value={numbers?.uniqueIssues ?? '—'} subtitle="Grouped by fingerprint" isPlaceholder={numbers?.uniqueIssues == null} accent="violet" />
            <MetricCard title="Critical errors" value={numbers?.critical ?? '—'} subtitle="Open critical issues" isPlaceholder={numbers?.critical == null} accent="amber" />
            <MetricCard title="Unresolved issues" value={numbers ? numbers.unresolved : '—'} subtitle="Open, acknowledged, investigating or reopened" isPlaceholder={!numbers} accent="blue" />
            <MetricCard title="Resolved issues" value={numbers?.resolved ?? '—'} subtitle="Marked resolved" isPlaceholder={numbers?.resolved == null} accent="green" />
            {/* A service name is text, not a number: em-card-text-value keeps it inside the card */}
            <div className="em-card-text-value">
              <MetricCard
                title="Most affected service"
                value={numbers?.topService ? toLabel(numbers.topService.service) : 'None'}
                subtitle={numbers?.topService ? `${numbers.topService.occurrences_in_window} occurrences` : `No errors in the ${windowChoice.label.toLowerCase()}`}
                isPlaceholder={!overview.services}
                accent="cyan"
              />
            </div>
            <MetricCard
              title="Error rate"
              value={numbers?.perHour ?? '—'}
              subtitle="Occurrences per hour (occurrences ÷ hours)"
              helperText="No per-request rate from the backend yet"
              isPlaceholder={numbers?.perHour == null}
              accent="pink"
            />
          </div>

          {health && (
            <p className="em-health">
              <StatusBadge variant={health.status === 'healthy' ? 'success' : 'warning'}>
                Monitoring {toLabel(health.status)}
              </StatusBadge>{' '}
              Release {health.release || '—'} · {toLabel(health.environment)} · checked {formatDate(health.checked_at)}
              {pipeline ? ` · queue ${pipeline.queue_size}/${pipeline.queue_maxsize}, dropped ${pipeline.dropped_events}` : ''}
            </p>
          )}

          <div className="em-grid">
            <Card title="Errors over time" subtitle={`Occurrences per ${windowChoice.bucket} · ${windowChoice.label}`} className="em-span-2">
              {overviewErrors.trends ? (
                <AlertMessage type="error" message={overviewErrors.trends.message} />
              ) : (
                <ErrorTrendChart points={overview.trends?.points || []} bucket={overview.trends?.bucket || windowChoice.bucket} />
              )}
            </Card>
            <Card title="Severity distribution" subtitle="Issues by severity">
              <BreakdownBars rows={severityRows} caption="Issues by severity" emptyText="No issues recorded." />
              <h4 className="em-subheading">By status</h4>
              <BreakdownBars rows={statusRows} caption="Issues by status" emptyText="No issues recorded." />
            </Card>
            <Card title="Errors by service" subtitle={`Occurrences · ${windowChoice.label}`}>
              {overviewErrors.services ? (
                <AlertMessage type="error" message={overviewErrors.services.message} />
              ) : (
                <BreakdownBars rows={serviceRows} caption="Error occurrences by service" emptyText="No service had errors in this window." />
              )}
            </Card>
            <Card title="Most frequent errors" subtitle="Top issues by occurrences">
              <IssueList issues={summary?.top_issues || []} onOpen={openIssue} emptyText="No issues recorded." />
            </Card>
            <Card title="Recent error activity" subtitle="Most recently seen issues">
              {overviewErrors.recent ? (
                <AlertMessage type="error" message={overviewErrors.recent.message} />
              ) : (
                <IssueList issues={overview.recent?.items || []} onOpen={openIssue} emptyText="No recent errors." />
              )}
            </Card>
          </div>
        </>
      )}

      <Card title="Error issues" subtitle="Search, filter and open grouped errors">
        <ErrorIssueTable api={api} onOpenIssue={openIssue} refreshToken={tableRefresh} onAuthError={handleAuthError} />
      </Card>

      <div ref={detailsRef}>
        {selectedIssueId !== null && (
          <ErrorIssueDetails
            key={selectedIssueId}
            api={api}
            issueId={selectedIssueId}
            onClose={() => setSelectedIssueId(null)}
            onChanged={handleIssueChanged}
            onAuthError={handleAuthError}
          />
        )}
      </div>
    </div>
  )
}

export default ErrorMonitoringPanel
