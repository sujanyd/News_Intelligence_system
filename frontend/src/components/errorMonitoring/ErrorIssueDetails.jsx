import React, { useCallback, useEffect, useState } from 'react'
import Card from '../Card'
import LoadingState from '../LoadingState'
import AlertMessage from '../AlertMessage'
import CopyButton from '../CopyButton'
import Pagination from '../Pagination'
import { SeverityBadge, IssueStatusBadge } from './ErrorCharts'
import { STATUSES, toLabel } from '../../api/errorMonitoringApi'
import { formatDate } from '../../utils/formatDate'
import { saveTextFile } from '../../utils/download'
import { buildDiagnosticSummary, findRelatedRecords } from '../../monitoring/errorMonitoringHelpers'

const OCCURRENCES_PER_PAGE = 10

/**
 * ErrorIssueDetails Component
 *
 * Everything about one grouped error issue: where it happens, the cleaned
 * stack trace, related records, each occurrence, the notes and the status
 * history. Admins can change the status and add notes (saved by the backend
 * and written to the audit log).
 *
 * All log text is shown as plain text (React escapes it), never as HTML, so
 * a message containing "<script>" cannot run.
 *
 * @param {Object} props
 * @param {Object} props.api - from createErrorMonitoringApi
 * @param {number} props.issueId
 * @param {() => void} props.onClose
 * @param {() => void} [props.onChanged] - called after a status change or note
 * @param {(error: Error) => void} [props.onAuthError]
 */
export function ErrorIssueDetails({ api, issueId, onClose, onChanged, onAuthError }) {
  const [issue, setIssue] = useState(null)
  const [loadError, setLoadError] = useState(null)
  const [reloadCount, setReloadCount] = useState(0)

  const [newStatus, setNewStatus] = useState('')
  const [statusNote, setStatusNote] = useState('')
  const [statusState, setStatusState] = useState({ saving: false, message: null, isError: false })

  const [note, setNote] = useState('')
  const [noteState, setNoteState] = useState({ saving: false, message: null, isError: false })

  const [occurrences, setOccurrences] = useState({ total: 0, items: [] })
  const [occurrencePage, setOccurrencePage] = useState(1)
  const [requestIdFilter, setRequestIdFilter] = useState('')
  const [appliedRequestId, setAppliedRequestId] = useState('')
  const [occurrenceError, setOccurrenceError] = useState(null)

  const [exportState, setExportState] = useState({ busy: null, message: null, isError: false })

  const handleFailure = useCallback(
    (error) => {
      if (error.status === 401 || error.status === 403) onAuthError?.(error)
    },
    [onAuthError]
  )

  // Load the issue
  useEffect(() => {
    let isCurrent = true
    api
      .getIssue(issueId)
      .then((result) => {
        if (!isCurrent) return
        setIssue(result)
        setLoadError(null)
      })
      .catch((error) => {
        if (!isCurrent) return
        setLoadError(error)
        handleFailure(error)
      })
    return () => {
      isCurrent = false
    }
  }, [api, issueId, reloadCount, handleFailure])

  // Load one page of occurrences
  useEffect(() => {
    let isCurrent = true
    api
      .listOccurrences(issueId, {
        skip: (occurrencePage - 1) * OCCURRENCES_PER_PAGE,
        limit: OCCURRENCES_PER_PAGE,
        requestId: appliedRequestId || undefined,
      })
      .then((result) => {
        if (!isCurrent) return
        setOccurrences({ total: result?.total ?? 0, items: Array.isArray(result?.items) ? result.items : [] })
        setOccurrenceError(null)
      })
      .catch((error) => {
        if (!isCurrent) return
        setOccurrenceError(error)
        handleFailure(error)
      })
    return () => {
      isCurrent = false
    }
  }, [api, issueId, occurrencePage, appliedRequestId, reloadCount, handleFailure])

  async function handleStatusSubmit(event) {
    event.preventDefault()
    if (!newStatus) return
    setStatusState({ saving: true, message: null, isError: false })
    try {
      const updated = await api.updateStatus(issueId, newStatus, statusNote)
      setIssue(updated)
      setStatusState({ saving: false, message: `Status changed to ${toLabel(newStatus)}.`, isError: false })
      setNewStatus('')
      setStatusNote('')
      onChanged?.()
    } catch (error) {
      setStatusState({ saving: false, message: error.message, isError: true })
      handleFailure(error)
    }
  }

  async function handleNoteSubmit(event) {
    event.preventDefault()
    if (!note.trim()) return
    setNoteState({ saving: true, message: null, isError: false })
    try {
      await api.addNote(issueId, note)
      setNote('')
      setNoteState({ saving: false, message: 'Note added.', isError: false })
      setReloadCount((count) => count + 1)
      onChanged?.()
    } catch (error) {
      setNoteState({ saving: false, message: error.message, isError: true })
      handleFailure(error)
    }
  }

  async function handleExport(format) {
    setExportState({ busy: format, message: null, isError: false })
    try {
      const file = await api.exportErrors({ format, issueId })
      saveTextFile(file.fileName, file.text, file.mimeType)
      setExportState({ busy: null, message: `Downloaded ${file.fileName}.`, isError: false })
    } catch (error) {
      setExportState({ busy: null, message: error.message, isError: true })
    }
  }

  const closeButton = (
    <button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>
      Close
    </button>
  )

  if (loadError) {
    return (
      <Card title={`Error issue #${issueId}`} action={closeButton}>
        <AlertMessage type="error" title="Could not load this issue:" message={loadError.message} onRetry={() => setReloadCount((c) => c + 1)} />
      </Card>
    )
  }
  if (!issue) {
    return (
      <Card title={`Error issue #${issueId}`} action={closeButton}>
        <LoadingState message="Loading issue details…" />
      </Card>
    )
  }

  const occurrence = issue.latest_occurrence || {}
  const stackTrace = issue.latest_stack_trace || occurrence.stack_trace || ''
  const history = Array.isArray(issue.status_history) ? issue.status_history : []
  const notes = history.filter((entry) => entry.from_status === entry.to_status && entry.note)
  const transitions = history.filter((entry) => entry.from_status !== entry.to_status)
  const related = findRelatedRecords(occurrence.context_json)
  const occurrencePages = Math.max(1, Math.ceil(occurrences.total / OCCURRENCES_PER_PAGE))

  const facts = [
    ['Error ID', `#${issue.id}`],
    ['Fingerprint', issue.fingerprint],
    ['Exception type', issue.exception_type],
    ['Error code', issue.error_code],
    ['Service', toLabel(issue.service)],
    ['Source file', issue.source_file],
    ['Function', issue.function_name],
    ['Line', issue.line_number],
    ['Release', issue.release],
    ['Environment', issue.environment],
    ['Occurrences', issue.occurrence_count],
    ['Reopened', issue.reopened_count],
    ['First seen', formatDate(issue.first_seen_at)],
    ['Last seen', formatDate(issue.last_seen_at)],
    ['Resolved at', issue.resolved_at ? formatDate(issue.resolved_at) : '—'],
    ['Request ID', issue.last_request_id],
  ]

  return (
    <Card
      title={`Error issue #${issue.id}`}
      subtitle={issue.title || issue.sanitized_message}
      badge={
        <span className="em-badges">
          <SeverityBadge severity={issue.severity} /> <IssueStatusBadge status={issue.status} />
        </span>
      }
      action={closeButton}
      className="em-details"
    >
      <div className="em-copy-row">
        <CopyButton text={`#${issue.id} ${issue.fingerprint || ''}`.trim()} label="Copy error ID" />
        {issue.last_request_id && <CopyButton text={issue.last_request_id} label="Copy request ID" />}
        {stackTrace && <CopyButton text={stackTrace} label="Copy stack trace" />}
        <CopyButton text={buildDiagnosticSummary(issue)} label="Copy diagnostic summary" />
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleExport('json')} disabled={Boolean(exportState.busy)}>
          {exportState.busy === 'json' ? 'Exporting…' : 'Export JSON'}
        </button>
        <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleExport('markdown')} disabled={Boolean(exportState.busy)}>
          {exportState.busy === 'markdown' ? 'Exporting…' : 'Export Markdown'}
        </button>
      </div>
      {exportState.message && <AlertMessage type={exportState.isError ? 'error' : 'success'} message={exportState.message} />}

      {issue.sanitized_message && issue.sanitized_message !== issue.title && (
        <p className="em-full-message">{issue.sanitized_message}</p>
      )}

      <dl className="em-facts">
        {facts.map(([label, value]) => (
          <div key={label} className="em-fact">
            <dt>{label}</dt>
            <dd>{value === null || value === undefined || value === '' ? '—' : String(value)}</dd>
          </div>
        ))}
      </dl>

      <section className="em-section" aria-labelledby="em-related-heading">
        <h4 id="em-related-heading">Related article or processing job</h4>
        {related.length === 0 && !occurrence.http_path && (
          <p className="em-muted">The backend recorded no related article, job or request for the latest occurrence.</p>
        )}
        {(related.length > 0 || occurrence.http_path) && (
          <ul className="em-related">
            {occurrence.http_path && (
              <li>
                <strong>Request:</strong> {occurrence.http_method} {occurrence.http_path}
                {occurrence.http_status ? ` → HTTP ${occurrence.http_status}` : ''}
              </li>
            )}
            {related.map((item) => (
              <li key={item.key}>
                <strong>{toLabel(item.key)}:</strong> {item.value}
              </li>
            ))}
          </ul>
        )}
        {occurrence.context_json && Object.keys(occurrence.context_json).length > 0 && (
          <details className="em-context">
            <summary>Full context of the latest occurrence</summary>
            <pre className="em-pre">{JSON.stringify(occurrence.context_json, null, 2)}</pre>
          </details>
        )}
      </section>

      <section className="em-section" aria-labelledby="em-stack-heading">
        <h4 id="em-stack-heading">Stack trace (sanitized)</h4>
        {stackTrace ? (
          <pre className="em-pre em-stack" tabIndex={0}>{stackTrace}</pre>
        ) : (
          <p className="em-muted">No stack trace was recorded for this issue.</p>
        )}
      </section>

      <div className="em-forms">
        <form className="em-form" onSubmit={handleStatusSubmit} aria-labelledby="em-status-heading">
          <h4 id="em-status-heading">Change status</h4>
          <label className="form-label" htmlFor="em-new-status">New status</label>
          <select id="em-new-status" className="form-input" value={newStatus} onChange={(event) => setNewStatus(event.target.value)}>
            <option value="">Choose a status…</option>
            {STATUSES.filter((status) => status !== issue.status).map((status) => (
              <option key={status} value={status}>{toLabel(status)}</option>
            ))}
          </select>
          <label className="form-label" htmlFor="em-status-note">Note (optional)</label>
          <textarea
            id="em-status-note"
            className="form-input"
            rows={2}
            maxLength={2000}
            placeholder="Why the status changes, e.g. the fix that was deployed"
            value={statusNote}
            onChange={(event) => setStatusNote(event.target.value)}
          />
          <button type="submit" className="btn btn-primary btn-sm" disabled={!newStatus || statusState.saving}>
            {statusState.saving ? 'Saving…' : 'Update status'}
          </button>
          {statusState.message && <AlertMessage type={statusState.isError ? 'error' : 'success'} message={statusState.message} />}
        </form>

        <form className="em-form" onSubmit={handleNoteSubmit} aria-labelledby="em-note-heading">
          <h4 id="em-note-heading">Add investigation note</h4>
          <label className="form-label" htmlFor="em-note">Note</label>
          <textarea
            id="em-note"
            className="form-input"
            rows={3}
            maxLength={2000}
            placeholder="What you found or tried. Do not paste passwords or tokens."
            value={note}
            onChange={(event) => setNote(event.target.value)}
          />
          <button type="submit" className="btn btn-primary btn-sm" disabled={!note.trim() || noteState.saving}>
            {noteState.saving ? 'Saving…' : 'Add note'}
          </button>
          {noteState.message && <AlertMessage type={noteState.isError ? 'error' : 'success'} message={noteState.message} />}
        </form>
      </div>

      <section className="em-section" aria-labelledby="em-notes-heading">
        <h4 id="em-notes-heading">Investigation notes</h4>
        <HistoryList entries={notes} emptyText="No investigation notes yet." showTransition={false} />
      </section>

      <section className="em-section" aria-labelledby="em-history-heading">
        <h4 id="em-history-heading">Resolution history</h4>
        <HistoryList entries={transitions} emptyText="The status has not changed yet." showTransition />
      </section>

      <section className="em-section" aria-labelledby="em-occ-heading">
        <h4 id="em-occ-heading">Occurrence history ({occurrences.total})</h4>
        <form
          className="em-inline-form"
          onSubmit={(event) => {
            event.preventDefault()
            setOccurrencePage(1)
            setAppliedRequestId(requestIdFilter.trim())
          }}
        >
          <label className="form-label" htmlFor="em-occ-request">Find by request ID</label>
          <input
            id="em-occ-request"
            type="search"
            className="form-input"
            placeholder="e.g. web-3F9A1C02B7D4"
            maxLength={64}
            value={requestIdFilter}
            onChange={(event) => setRequestIdFilter(event.target.value)}
          />
          <button type="submit" className="btn btn-secondary btn-sm">Find</button>
        </form>
        {occurrenceError && <AlertMessage type="error" title="Could not load occurrences:" message={occurrenceError.message} />}
        {!occurrenceError && occurrences.items.length === 0 && (
          <p className="em-muted">
            {appliedRequestId ? `No occurrence has request ID ${appliedRequestId}.` : 'No occurrences recorded.'}
          </p>
        )}
        {occurrences.items.length > 0 && (
          <ol className="em-occurrences">
            {occurrences.items.map((item) => (
              <li key={item.id} className="em-occurrence">
                <div className="em-occurrence-top">
                  <span>{formatDate(item.occurred_at)}</span>
                  <SeverityBadge severity={item.severity} />
                  {item.http_status ? <span className="em-code">HTTP {item.http_status}</span> : null}
                  {item.release ? <span className="em-muted em-small">release {item.release}</span> : null}
                </div>
                <div className="em-occurrence-body">{item.sanitized_message}</div>
                <div className="em-occurrence-meta">
                  {item.http_method || item.http_path ? `${item.http_method || ''} ${item.http_path || ''}`.trim() : null}
                  {item.request_id && (
                    <span>
                      {' '}Request ID <code>{item.request_id}</code> <CopyButton text={item.request_id} label="Copy" />
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ol>
        )}
        {occurrences.total > OCCURRENCES_PER_PAGE && (
          <Pagination
            currentPage={occurrencePage}
            totalPages={occurrencePages}
            hasNextPage={occurrencePage < occurrencePages}
            onPageChange={setOccurrencePage}
          />
        )}
      </section>
    </Card>
  )
}

function HistoryList({ entries, emptyText, showTransition }) {
  if (entries.length === 0) return <p className="em-muted">{emptyText}</p>
  return (
    <ol className="em-history">
      {entries.map((entry) => (
        <li key={entry.id} className="em-history-item">
          <div className="em-history-top">
            <span>{formatDate(entry.created_at)}</span>
            {showTransition && (
              <span>
                <IssueStatusBadge status={entry.from_status} /> → <IssueStatusBadge status={entry.to_status} />
              </span>
            )}
            <span className="em-muted em-small">
              {entry.is_automated ? 'Automatic' : entry.changed_by_email || 'Administrator'}
            </span>
          </div>
          {entry.note && <p className="em-history-note">{entry.note}</p>}
        </li>
      ))}
    </ol>
  )
}

export default ErrorIssueDetails
