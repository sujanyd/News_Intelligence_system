import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import DataTable from '../DataTable'
import Pagination from '../Pagination'
import LoadingState from '../LoadingState'
import EmptyState from '../EmptyState'
import AlertMessage from '../AlertMessage'
import { SeverityBadge, IssueStatusBadge } from './ErrorCharts'
import { SERVICES, SEVERITIES, STATUSES, toLabel } from '../../api/errorMonitoringApi'
import { formatDate } from '../../utils/formatDate'
import { saveTextFile } from '../../utils/download'
import { filterByLastSeen } from '../../monitoring/errorMonitoringHelpers'

export const PAGE_SIZE = 20

const EMPTY_FILTERS = {
  search: '',
  severity: '',
  service: '',
  status: '',
  release: '',
  dateFrom: '',
  dateTo: '',
  sortBy: 'last_seen_at',
  sortOrder: 'desc',
}

/**
 * ErrorIssueTable Component
 *
 * The list of grouped error issues with search, filters, sorting, pages and
 * export. Search, severity, service, status, release and sorting are done by
 * the backend (GET /admin/errors/issues). The date range works on the
 * current page only, because the backend does not offer it (noted on screen).
 *
 * @param {Object} props
 * @param {ReturnType<import('../../api/errorMonitoringApi').createErrorMonitoringApi>} props.api
 * @param {(issueId: number) => void} props.onOpenIssue
 * @param {number} props.refreshToken - changes when the list should reload quietly
 * @param {(error: Error) => void} [props.onAuthError] - called on 401/403
 */
export function ErrorIssueTable({ api, onOpenIssue, refreshToken, onAuthError }) {
  const [filters, setFilters] = useState(EMPTY_FILTERS)
  const [searchText, setSearchText] = useState('')
  const [page, setPage] = useState(1)
  // What was last loaded, and for which filters/page ("key"). While the key
  // of the current filters differs from the loaded one, the table is loading.
  const [loaded, setLoaded] = useState({ key: null, total: 0, items: [], error: null })
  const [exportState, setExportState] = useState({ busy: null, message: null, isError: false })

  // Wait until the admin stops typing before searching
  useEffect(() => {
    const timer = setTimeout(() => {
      setFilters((current) => (current.search === searchText ? current : { ...current, search: searchText }))
      setPage(1)
    }, 350)
    return () => clearTimeout(timer)
  }, [searchText])

  const queryKey = JSON.stringify([
    filters.search,
    filters.severity,
    filters.service,
    filters.status,
    filters.release,
    filters.sortBy,
    filters.sortOrder,
    page,
  ])

  // Asks the backend for the current page (no state is changed here)
  const fetchPage = useCallback(
    () =>
      api.listIssues({
        search: filters.search,
        severity: filters.severity,
        service: filters.service,
        status: filters.status,
        release: filters.release,
        sortBy: filters.sortBy,
        sortOrder: filters.sortOrder,
        skip: (page - 1) * PAGE_SIZE,
        limit: PAGE_SIZE,
      }),
    [api, filters.search, filters.severity, filters.service, filters.status, filters.release, filters.sortBy, filters.sortOrder, page]
  )

  // Loads the current page and stores the answer (or the error)
  const load = useCallback(
    () =>
      fetchPage()
        .then((result) =>
          setLoaded({
            key: queryKey,
            total: result?.total ?? 0,
            items: Array.isArray(result?.items) ? result.items : [],
            error: null,
          })
        )
        .catch((loadError) => {
          setLoaded((current) => ({ ...current, key: queryKey, error: loadError }))
          if (loadError.status === 401 || loadError.status === 403) onAuthError?.(loadError)
        }),
    [fetchPage, queryKey, onAuthError]
  )

  // Full load when filters or the page change
  useEffect(() => {
    load()
  }, [load])

  // Quiet reload when the overview refreshes (polling). A ref keeps the
  // latest "load" so this runs only when refreshToken changes.
  const loadRef = useRef(load)
  useEffect(() => {
    loadRef.current = load
  }, [load])
  useEffect(() => {
    if (refreshToken > 0) loadRef.current()
  }, [refreshToken])

  function changeFilter(name, value) {
    setFilters((current) => ({ ...current, [name]: value }))
    if (name !== 'dateFrom' && name !== 'dateTo') setPage(1)
  }

  function clearFilters() {
    setSearchText('')
    setFilters(EMPTY_FILTERS)
    setPage(1)
  }

  async function handleExport(format) {
    setExportState({ busy: format, message: null, isError: false })
    try {
      const file = await api.exportErrors({
        format,
        status: filters.status,
        severity: filters.severity,
        service: filters.service,
        limit: 200,
      })
      saveTextFile(file.fileName, file.text, file.mimeType)
      setExportState({ busy: null, message: `Downloaded ${file.fileName}.`, isError: false })
    } catch (exportError) {
      setExportState({ busy: null, message: exportError.message, isError: true })
    }
  }

  const isLoading = loaded.key !== queryKey
  const error = isLoading ? null : loaded.error
  const data = loaded
  const visibleItems = useMemo(
    () => filterByLastSeen(loaded.items, filters.dateFrom, filters.dateTo),
    [loaded.items, filters.dateFrom, filters.dateTo]
  )
  const totalPages = Math.max(1, Math.ceil(data.total / PAGE_SIZE))
  const hasDateFilter = Boolean(filters.dateFrom || filters.dateTo)

  const columns = [
    { key: 'severity', label: 'Severity', render: (issue) => <SeverityBadge severity={issue.severity} /> },
    {
      key: 'error_code',
      label: 'Error code',
      render: (issue) => <code className="em-code">{issue.error_code || issue.exception_type || '—'}</code>,
    },
    { key: 'service', label: 'Service', render: (issue) => toLabel(issue.service) },
    {
      key: 'message',
      label: 'Error message',
      render: (issue) => <span className="em-message">{issue.title || issue.sanitized_message || '—'}</span>,
    },
    { key: 'occurrence_count', label: 'Occurrences', render: (issue) => issue.occurrence_count },
    { key: 'first_seen_at', label: 'First seen', render: (issue) => formatDate(issue.first_seen_at) },
    { key: 'last_seen_at', label: 'Last seen', render: (issue) => formatDate(issue.last_seen_at) },
    { key: 'status', label: 'Status', render: (issue) => <IssueStatusBadge status={issue.status} /> },
    { key: 'release', label: 'Release', render: (issue) => issue.release || '—' },
    {
      key: 'actions',
      label: 'Actions',
      render: (issue) => (
        <button
          type="button"
          className="btn btn-secondary btn-sm"
          onClick={() => onOpenIssue(issue.id)}
          aria-label={`View details of issue ${issue.id}`}
        >
          View
        </button>
      ),
    },
  ]

  return (
    <div className="em-issue-table">
      <div className="em-filters" role="search">
        <div className="em-filter em-filter-wide">
          <label className="form-label" htmlFor="em-search">Search</label>
          <input
            id="em-search"
            type="search"
            className="form-input"
            placeholder="Message, error code, file, function…"
            value={searchText}
            maxLength={120}
            onChange={(event) => setSearchText(event.target.value)}
          />
        </div>
        <FilterSelect id="em-severity" label="Severity" value={filters.severity} options={SEVERITIES} onChange={(v) => changeFilter('severity', v)} />
        <FilterSelect id="em-service" label="Service" value={filters.service} options={SERVICES} onChange={(v) => changeFilter('service', v)} />
        <FilterSelect id="em-status" label="Status" value={filters.status} options={STATUSES} onChange={(v) => changeFilter('status', v)} />
        <div className="em-filter">
          <label className="form-label" htmlFor="em-release">Release</label>
          <input
            id="em-release"
            type="text"
            className="form-input"
            placeholder="e.g. 0.1.0"
            value={filters.release}
            maxLength={64}
            onChange={(event) => changeFilter('release', event.target.value)}
          />
        </div>
        <div className="em-filter">
          <label className="form-label" htmlFor="em-date-from">Last seen from</label>
          <input id="em-date-from" type="date" className="form-input" value={filters.dateFrom} onChange={(event) => changeFilter('dateFrom', event.target.value)} />
        </div>
        <div className="em-filter">
          <label className="form-label" htmlFor="em-date-to">Last seen to</label>
          <input id="em-date-to" type="date" className="form-input" value={filters.dateTo} onChange={(event) => changeFilter('dateTo', event.target.value)} />
        </div>
        <div className="em-filter">
          <label className="form-label" htmlFor="em-sort">Sort by</label>
          <select
            id="em-sort"
            className="form-input"
            value={`${filters.sortBy}:${filters.sortOrder}`}
            onChange={(event) => {
              const [sortBy, sortOrder] = event.target.value.split(':')
              setFilters((current) => ({ ...current, sortBy, sortOrder }))
              setPage(1)
            }}
          >
            <option value="last_seen_at:desc">Last seen (newest)</option>
            <option value="last_seen_at:asc">Last seen (oldest)</option>
            <option value="first_seen_at:desc">First seen (newest)</option>
            <option value="occurrence_count:desc">Most occurrences</option>
            <option value="severity:desc">Severity (highest)</option>
          </select>
        </div>
      </div>

      <div className="em-table-toolbar">
        <span className="result-count">
          {data.total} issue{data.total === 1 ? '' : 's'} match the filters
          {hasDateFilter ? ` · ${visibleItems.length} on this page in the date range` : ''}
        </span>
        <div className="em-toolbar-actions">
          <button type="button" className="btn btn-ghost btn-sm" onClick={clearFilters}>Clear filters</button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleExport('json')} disabled={Boolean(exportState.busy)}>
            {exportState.busy === 'json' ? 'Exporting…' : 'Export JSON'}
          </button>
          <button type="button" className="btn btn-secondary btn-sm" onClick={() => handleExport('markdown')} disabled={Boolean(exportState.busy)}>
            {exportState.busy === 'markdown' ? 'Exporting…' : 'Export Markdown'}
          </button>
        </div>
      </div>
      <p className="em-muted em-small">
        Exports are made by the backend, already cleaned of secrets, and use the severity, service and
        status filters (up to 200 issues).
        {hasDateFilter ? ' The date range only narrows the page shown here: the backend has no date filter yet.' : ''}
      </p>
      {exportState.message && (
        <AlertMessage type={exportState.isError ? 'error' : 'success'} message={exportState.message} />
      )}

      {isLoading && <LoadingState message="Loading error issues…" />}
      {!isLoading && error && <AlertMessage type="error" title="Could not load issues:" message={error.message} onRetry={() => load()} />}
      {!isLoading && !error && visibleItems.length === 0 && (
        <EmptyState
          title={data.total === 0 ? 'No error issues' : 'No issues in this date range'}
          description={
            data.total === 0
              ? 'No grouped errors match these filters. That is good news, or the filters are too narrow.'
              : 'None of the issues on this page were last seen in the chosen dates.'
          }
        />
      )}
      {!isLoading && !error && visibleItems.length > 0 && (
        <DataTable caption="Grouped error issues" columns={columns} rows={visibleItems} />
      )}

      {!isLoading && data.total > PAGE_SIZE && (
        <Pagination
          currentPage={page}
          totalPages={totalPages}
          hasNextPage={page < totalPages}
          onPageChange={setPage}
        />
      )}
    </div>
  )
}

function FilterSelect({ id, label, value, options, onChange }) {
  return (
    <div className="em-filter">
      <label className="form-label" htmlFor={id}>{label}</label>
      <select id={id} className="form-input" value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">All</option>
        {options.map((option) => (
          <option key={option} value={option}>{toLabel(option)}</option>
        ))}
      </select>
    </div>
  )
}

export default ErrorIssueTable
