import React, { useEffect, useState } from 'react'
import Card from './Card'
import StatusBadge from './StatusBadge'
import AlertMessage from './AlertMessage'
import DataTable from './DataTable'
import { INGESTION_AVAILABLE, fetchLatestCollectionTime, fetchSchedulerStatus } from '../api/newsApi'
import { formatDate } from '../utils/formatDate'

/**
 * IngestionPanel Component
 *
 * The "Run News Collection" button and the result of the last run.
 *
 * - While a run is going, the button is disabled, so it cannot be started twice.
 * - Only the numbers the backend really sent are shown.
 * - The result is only kept while this page is open: the backend does not
 *   save a history of runs.
 * - "Last article collected" is the newest retrieved_at of the articles
 *   (see fetchLatestCollectionTime), loaded on open and after each run.
 * - "Automatic collection" comes from GET /ingestion/scheduler/status
 *   (real backend only). The backend counts runs only since it last started.
 *
 * @param {Object} props
 * @param {boolean} props.isAvailable - false when collection cannot run (e.g. mock mode)
 * @param {string} [props.unavailableReason] - shown under the disabled button
 * @param {() => Promise<{ counts: Array, feeds: Array }>} props.onRun - starts one run
 * @param {(result) => void} [props.onSuccess] - called with the result after a successful run
 *   (to reload the lists)
 */
export function IngestionPanel({ isAvailable, unavailableReason, onRun, onSuccess }) {
  const [isRunning, setIsRunning] = useState(false)
  const [result, setResult] = useState(null)
  const [errorMessage, setErrorMessage] = useState('')

  // { latestRetrievedAt, articlesChecked }, null while loading, 'failed' on error
  const [latest, setLatest] = useState(null)
  const [latestReloadCount, setLatestReloadCount] = useState(0)

  // The automatic collection: the backend's status, null while loading, 'failed' on error
  const [scheduler, setScheduler] = useState(null)

  useEffect(() => {
    if (!INGESTION_AVAILABLE) return undefined
    let isCurrentRequest = true
    fetchSchedulerStatus()
      .then((value) => {
        if (isCurrentRequest) setScheduler(value)
      })
      .catch(() => {
        if (isCurrentRequest) setScheduler('failed')
      })
    return () => {
      isCurrentRequest = false
    }
  }, [latestReloadCount])

  function renderScheduler() {
    if (scheduler === null) return 'Loading...'
    if (scheduler === 'failed') return 'Status could not be loaded'
    if (!scheduler.enabled) return 'Off (news is only collected when someone presses the button)'

    const parts = [
      scheduler.interval_minutes ? `On, every ${scheduler.interval_minutes} minutes` : 'On',
    ]
    if (scheduler.total_runs !== null) {
      const failed = scheduler.failed_runs ? `, ${scheduler.failed_runs} failed` : ''
      parts.push(
        `${scheduler.total_runs} automatic ${scheduler.total_runs === 1 ? 'run' : 'runs'} since the backend started${failed}`
      )
    }
    const lastRun = scheduler.last_run
    if (scheduler.last_run_time && lastRun) {
      if (lastRun.status === 'failed') {
        parts.push(`last run ${formatDate(scheduler.last_run_time)} failed${lastRun.error ? `: ${lastRun.error}` : ''}`)
      } else {
        const inserted =
          lastRun.articles_inserted === null ? '' : `, ${lastRun.articles_inserted} new articles`
        parts.push(`last run ${formatDate(scheduler.last_run_time)}${inserted}`)
      }
    } else {
      parts.push('no automatic run yet')
    }
    return parts.join(' · ')
  }

  useEffect(() => {
    let isCurrentRequest = true
    fetchLatestCollectionTime()
      .then((value) => {
        if (isCurrentRequest) setLatest(value)
      })
      .catch(() => {
        if (isCurrentRequest) setLatest('failed')
      })
    return () => {
      isCurrentRequest = false
    }
  }, [latestReloadCount])

  function renderLatest() {
    if (latest === null) return 'Loading...'
    if (latest === 'failed') return 'Could not be loaded'
    if (!latest.latestRetrievedAt) return 'No articles collected yet'
    return formatDate(latest.latestRetrievedAt)
  }

  async function handleRun() {
    if (isRunning) return // a run is already going
    setIsRunning(true)
    setResult(null)
    setErrorMessage('')
    try {
      const runResult = await onRun()
      setResult(runResult)
      setLatestReloadCount((count) => count + 1)
      if (onSuccess) onSuccess(runResult)
    } catch (error) {
      setErrorMessage(error.message)
    } finally {
      setIsRunning(false)
    }
  }

  // One row per feed in the result table
  const feedColumns = [
    { key: 'source_name', label: 'Feed', render: (feed) => <strong>{feed.source_name}</strong> },
    {
      key: 'status',
      label: 'Status',
      render: (feed) => {
        if (feed.status === 'success') return <StatusBadge variant="success">Success</StatusBadge>
        if (feed.status === 'error') return <StatusBadge variant="warning">Failed</StatusBadge>
        return feed.status || 'Not provided'
      },
    },
    {
      key: 'articles_inserted',
      label: 'New',
      render: (feed) => (feed.articles_inserted === null ? 'Not provided' : feed.articles_inserted),
    },
    {
      key: 'articles_skipped_duplicate',
      label: 'Duplicates',
      render: (feed) =>
        feed.articles_skipped_duplicate === null ? 'Not provided' : feed.articles_skipped_duplicate,
    },
    { key: 'error', label: 'Error', render: (feed) => feed.error || '-' },
  ]

  // Only worth a label when collection cannot run
  const statusBadge = isAvailable ? null : <StatusBadge variant="warning">Not available</StatusBadge>

  return (
    <Card
      title="News Collection"
      subtitle="Fetch the latest articles from the backend's RSS feeds"
      badge={statusBadge}
    >
      <button
        type="button"
        className="btn btn-primary"
        onClick={handleRun}
        disabled={!isAvailable || isRunning}
        aria-busy={isRunning}
      >
        {isRunning ? (
          <span className="loading-spinner-wrap">
            <span className="spinner" aria-hidden="true" /> Collecting news...
          </span>
        ) : (
          'Run News Collection'
        )}
      </button>

      <p className="ingestion-note" data-testid="latest-collection">
        <strong>Last article collected:</strong> {renderLatest()}
        <br />
        The newest collection time among the 100 most recently published articles.
      </p>

      {INGESTION_AVAILABLE && (
        <p className="ingestion-note" data-testid="scheduler-status">
          <strong>Automatic collection:</strong> {renderScheduler()}
        </p>
      )}

      {/* Without this, a failed status stays failed until the page is reloaded */}
      {(latest === 'failed' || scheduler === 'failed') && (
        <button
          type="button"
          className="btn btn-ghost btn-sm"
          onClick={() => setLatestReloadCount((count) => count + 1)}
        >
          Reload collection status
        </button>
      )}

      {isRunning && (
        <p className="ingestion-note" role="status">
          Reading every RSS feed. This can take up to a minute.
        </p>
      )}

      {!isAvailable && unavailableReason && <p className="ingestion-note">{unavailableReason}</p>}

      {errorMessage && (
        <AlertMessage type="error" title="News collection failed." message={errorMessage} />
      )}

      {result && (
        <div className="ingestion-result">
          <AlertMessage type="success" message="News collection finished." />

          {result.counts.length > 0 ? (
            <dl className="ingestion-counts">
              {result.counts.map((count) => (
                <div key={count.key}>
                  <dt>{count.label}</dt>
                  <dd>{count.value}</dd>
                </div>
              ))}
            </dl>
          ) : (
            <p className="ingestion-note">The backend did not send any counts for this run.</p>
          )}

          {result.feeds.length > 0 && (
            <div className="ingestion-feeds">
              <h4 className="details-heading">Result for each feed</h4>
              <DataTable columns={feedColumns} rows={result.feeds} caption="Result for each feed" />
            </div>
          )}

          <p className="ingestion-note">
            This is the result of the run you just started. It is not saved, so it
            disappears when you leave this page.
          </p>
        </div>
      )}
    </Card>
  )
}

export default IngestionPanel
