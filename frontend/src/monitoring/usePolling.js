import { useEffect, useRef } from 'react'

// Never wait longer than 5 minutes between tries, even after many failures
export const MAX_POLL_DELAY_MS = 5 * 60 * 1000

// Default refresh time for the Error Monitoring page. It can be changed at
// build time with VITE_ERROR_MONITORING_POLL_SECONDS (0 switches it off).
const configured = Number(import.meta.env.VITE_ERROR_MONITORING_POLL_SECONDS)
export const DEFAULT_POLL_SECONDS = Number.isFinite(configured) && configured >= 0 ? configured : 30

/**
 * The time to wait before the next refresh.
 * After each failure in a row the wait doubles (30s, 60s, 120s…), so a
 * backend that is down is not flooded with requests.
 */
export function nextPollDelay(intervalMs, failuresInARow) {
  return Math.min(intervalMs * 2 ** Math.min(failuresInARow, 10), MAX_POLL_DELAY_MS)
}

/**
 * Runs `task` every `intervalMs` milliseconds, efficiently:
 *   - only one request at a time (the next one starts after the last finished)
 *   - paused while the browser tab is hidden; refreshes once when it is shown again
 *   - waits longer after failures (see nextPollDelay)
 *   - stops completely when `enabled` is false (e.g. the session expired)
 *
 * `task` returns true (or nothing) when it worked and false when it failed.
 *
 * @param {() => Promise<boolean | void>} task
 * @param {{ intervalMs: number, enabled?: boolean }} options
 */
export function usePolling(task, { intervalMs, enabled = true }) {
  const taskRef = useRef(task)
  useEffect(() => {
    taskRef.current = task
  }, [task])

  useEffect(() => {
    if (!enabled || !intervalMs || intervalMs <= 0) return undefined

    let timer = null
    let stopped = false
    let failures = 0

    const isHidden = () => typeof document !== 'undefined' && document.visibilityState === 'hidden'

    function schedule() {
      clearTimeout(timer)
      timer = setTimeout(tick, nextPollDelay(intervalMs, failures))
    }

    async function tick() {
      if (stopped) return
      if (isHidden()) return // paused: handleVisibility starts again
      try {
        const worked = await taskRef.current()
        failures = worked === false ? failures + 1 : 0
      } catch {
        failures += 1
      }
      if (!stopped) schedule()
    }

    function handleVisibility() {
      clearTimeout(timer)
      if (!isHidden()) tick()
    }

    document.addEventListener('visibilitychange', handleVisibility)
    schedule()
    return () => {
      stopped = true
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', handleVisibility)
    }
  }, [enabled, intervalMs])
}
