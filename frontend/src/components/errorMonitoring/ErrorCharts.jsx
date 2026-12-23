import React from 'react'
import StatusBadge from '../StatusBadge'
import EmptyState from '../EmptyState'
import { toLabel } from '../../api/errorMonitoringApi'
import { formatDate } from '../../utils/formatDate'
import { SEVERITY_VARIANT, STATUS_VARIANT } from '../../monitoring/errorMonitoringHelpers'

/**
 * Small charts and lists for the Error Monitoring overview.
 *
 * They are drawn with plain SVG and CSS (no chart library), so the app gets
 * no new dependency. Every number comes straight from the backend; nothing
 * is estimated here. Each chart also has a text version for screen readers.
 */

export function SeverityBadge({ severity }) {
  return <StatusBadge variant={SEVERITY_VARIANT[severity] || 'neutral'}>{toLabel(severity)}</StatusBadge>
}

export function IssueStatusBadge({ status }) {
  return <StatusBadge variant={STATUS_VARIANT[status] || 'neutral'}>{toLabel(status)}</StatusBadge>
}

/** "2026-12-23T01:00:00Z" -> "01:00" (hour buckets) or "23 Dec" (day buckets). */
function bucketLabel(isoDate, bucket) {
  const date = new Date(isoDate)
  if (Number.isNaN(date.getTime())) return ''
  return bucket === 'day'
    ? date.toLocaleDateString(undefined, { day: 'numeric', month: 'short' })
    : date.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' })
}

/**
 * Error occurrences over time, as stacked bars:
 * critical (darkest), error, warning, and "other" for the rest of the total.
 *
 * @param {{ points: Array<{bucket_start: string, total: number, critical?: number, error?: number, warning?: number}>, bucket: string }} props
 */
export function ErrorTrendChart({ points = [], bucket = 'hour' }) {
  if (points.length === 0) {
    return <EmptyState title="No errors in this period" description="The backend recorded no error occurrences in the selected time window." />
  }

  const width = 640
  const height = 180
  const padTop = 10
  const padBottom = 24
  const maxTotal = Math.max(1, ...points.map((p) => p.total || 0))
  const slot = width / points.length
  const barWidth = Math.max(2, slot * 0.7)
  const scale = (value) => ((value || 0) / maxTotal) * (height - padTop - padBottom)
  const totalInWindow = points.reduce((sum, p) => sum + (p.total || 0), 0)

  return (
    <figure className="em-chart">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="em-trend-svg"
        role="img"
        aria-label={`Error occurrences per ${bucket}: ${totalInWindow} in total, highest ${maxTotal} in one ${bucket}.`}
        preserveAspectRatio="none"
      >
        <line x1="0" y1={height - padBottom} x2={width} y2={height - padBottom} className="em-axis" />
        {points.map((point, index) => {
          const x = index * slot + (slot - barWidth) / 2
          let y = height - padBottom
          const critical = point.critical || 0
          const error = point.error || 0
          const warning = point.warning || 0
          const other = Math.max(0, (point.total || 0) - critical - error - warning)
          const parts = [
            ['critical', critical],
            ['error', error],
            ['warning', warning],
            ['other', other],
          ]
          return (
            <g key={point.bucket_start}>
              <title>{`${bucketLabel(point.bucket_start, bucket)}: ${point.total} (critical ${critical}, error ${error}, warning ${warning})`}</title>
              {parts.map(([name, value]) => {
                if (!value) return null
                const h = scale(value)
                y -= h
                return <rect key={name} x={x} y={y} width={barWidth} height={h} className={`em-bar em-bar-${name}`} />
              })}
            </g>
          )
        })}
        <text x="0" y={height - 6} className="em-axis-label">
          {bucketLabel(points[0].bucket_start, bucket)}
        </text>
        <text x={width} y={height - 6} textAnchor="end" className="em-axis-label">
          {bucketLabel(points[points.length - 1].bucket_start, bucket)}
        </text>
      </svg>
      <figcaption className="em-legend">
        <span><i className="em-swatch em-bar-critical" /> Critical</span>
        <span><i className="em-swatch em-bar-error" /> Error</span>
        <span><i className="em-swatch em-bar-warning" /> Warning</span>
        <span><i className="em-swatch em-bar-other" /> Other</span>
        <span className="em-legend-note">Highest bar: {maxTotal}</span>
      </figcaption>
      <details className="em-chart-table">
        <summary>Show as a table</summary>
        <div className="table-wrapper">
          <table className="data-table">
            <thead>
              <tr>
                <th scope="col">{bucket === 'day' ? 'Day' : 'Hour'}</th>
                <th scope="col">Total</th>
                <th scope="col">Critical</th>
                <th scope="col">Error</th>
                <th scope="col">Warning</th>
              </tr>
            </thead>
            <tbody>
              {points.map((point) => (
                <tr key={point.bucket_start}>
                  <td>{formatDate(point.bucket_start)}</td>
                  <td>{point.total}</td>
                  <td>{point.critical ?? 0}</td>
                  <td>{point.error ?? 0}</td>
                  <td>{point.warning ?? 0}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  )
}

/**
 * Horizontal bars, one per row, e.g. issues per severity or errors per service.
 *
 * @param {{ rows: Array<{ key: string, label: string, value: number, variant?: string }>, emptyText: string, caption: string }} props
 */
export function BreakdownBars({ rows, emptyText, caption }) {
  const visible = rows.filter((row) => row.value > 0)
  if (visible.length === 0) return <p className="em-muted">{emptyText}</p>
  const max = Math.max(...visible.map((row) => row.value))
  return (
    <ul className="em-bars" aria-label={caption}>
      {visible.map((row) => (
        <li key={row.key} className="em-bars-row">
          <span className="em-bars-label">{row.label}</span>
          <span className="em-bars-track" aria-hidden="true">
            <span
              className={`em-bars-fill em-fill-${row.variant || 'neutral'}`}
              style={{ width: `${Math.max(3, (row.value / max) * 100)}%` }}
            />
          </span>
          <span className="em-bars-value">{row.value}</span>
        </li>
      ))}
    </ul>
  )
}

/**
 * A short list of issues (most frequent, or most recent).
 *
 * @param {{ issues: Array<Object>, onOpen: (id: number) => void, emptyText: string, showCount?: boolean }} props
 */
export function IssueList({ issues = [], onOpen, emptyText, showCount = true }) {
  if (issues.length === 0) return <p className="em-muted">{emptyText}</p>
  return (
    <ol className="em-issue-list">
      {issues.map((issue) => (
        <li key={issue.id} className="em-issue-list-item">
          <button type="button" className="em-issue-link" onClick={() => onOpen(issue.id)}>
            <span className="em-issue-title">{issue.title || issue.sanitized_message || `Issue #${issue.id}`}</span>
          </button>
          <span className="em-issue-meta">
            <SeverityBadge severity={issue.severity} /> {toLabel(issue.service)}
            {showCount ? ` · ${issue.occurrence_count} occurrence${issue.occurrence_count === 1 ? '' : 's'}` : ''}
            {' · last seen '}
            {formatDate(issue.last_seen_at)}
          </span>
        </li>
      ))}
    </ol>
  )
}
