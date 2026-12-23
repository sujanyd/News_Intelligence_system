"""
Periodic RSS Background Scheduler.

Responsible for:
1. Running background ingestion periodically based on environment configuration.
2. Safe multi-worker duplicate prevention using a dedicated PostgreSQL advisory-lock
   connection completely isolated from the ORM ingestion session (preventing connection
   pool lock leakage across per-feed commits/rollbacks or exceptions).
3. Accurate status reporting distinguishing success, partial_failure, failed,
   skipped_locked, skipped (local overlap), and no_sources.
4. Cooperative thread cancellation and guaranteed lock release on shutdown or errors.
"""

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import threading
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy import text

from app.core.config import settings
from app.db.session import SessionLocal
from app.schemas.ingestion import IngestionSummaryResponse
from app.services.rss_ingestion import run_rss_ingestion

logger = logging.getLogger(__name__)

# Deterministic 64-bit PostgreSQL advisory lock key for distributed RSS scheduler coordination
_PG_SCHEDULER_ADVISORY_LOCK_KEY = 7842190341256789


@dataclass
class SchedulerCycleOutcome:
    """Structured internal outcome of one synchronous scheduler ingestion cycle."""
    status: str  # 'success' | 'partial_failure' | 'failed' | 'skipped_locked' | 'no_sources' | 'cancelled'
    summary: Optional[IngestionSummaryResponse] = None
    reason: Optional[str] = None
    error_details: List[str] = field(default_factory=list)


class RSSBackgroundScheduler:
    """
    Manages the background execution loop for RSS feed polling.
    Ensures safe single-worker execution with explicit advisory-lock ownership,
    isolated lock connections, accurate status classification, and clean shutdown.
    """

    def __init__(
        self,
        interval_minutes: Optional[int] = None,
        enabled: Optional[bool] = None,
        initial_delay_seconds: Optional[int] = None,
        session_factory: Optional[Callable[[], Any]] = None,
        ingestion_fn: Optional[Callable[..., IngestionSummaryResponse]] = None,
        advisory_lock_key: int = _PG_SCHEDULER_ADVISORY_LOCK_KEY,
    ):
        self.interval_minutes = (
            interval_minutes
            if interval_minutes is not None
            else settings.RSS_SCHEDULER_INTERVAL_MINUTES
        )
        self.enabled = (
            enabled if enabled is not None else settings.RSS_SCHEDULER_ENABLED
        )
        self.initial_delay_seconds = (
            initial_delay_seconds
            if initial_delay_seconds is not None
            else settings.RSS_SCHEDULER_INITIAL_DELAY_SECONDS
        )
        self._session_factory = session_factory or SessionLocal
        self._ingestion_fn = ingestion_fn or run_rss_ingestion
        self._advisory_lock_key = advisory_lock_key

        self._task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
        self._cancel_event = threading.Event()
        self._is_running = False
        self._last_run_time: Optional[datetime] = None
        self._last_run_summary: Optional[Dict[str, Any]] = None
        self._total_runs = 0
        self._failed_runs = 0
        self._skipped_runs = 0

    @property
    def is_running(self) -> bool:
        return self._is_running and self._task is not None and not self._task.done()

    @property
    def status(self) -> Dict[str, Any]:
        return {
            "enabled": self.enabled,
            "is_running": self.is_running,
            "interval_minutes": self.interval_minutes,
            "total_runs": self._total_runs,
            "failed_runs": self._failed_runs,
            "skipped_runs": self._skipped_runs,
            "last_run_time": (
                self._last_run_time.isoformat() if self._last_run_time else None
            ),
            "last_run_summary": self._last_run_summary,
        }

    async def start(self) -> None:
        """Starts the background ingestion task loop if enabled."""
        if not self.enabled:
            logger.info("RSS background scheduler is disabled via configuration.")
            return

        if self.is_running:
            logger.warning("RSS background scheduler is already running.")
            return

        self._cancel_event.clear()
        self._is_running = True
        self._task = asyncio.create_task(self._run_loop())
        logger.info(
            "RSS background scheduler started (interval: %d minutes, initial delay: %d seconds).",
            self.interval_minutes,
            self.initial_delay_seconds,
        )

    async def stop(self) -> None:
        """Signals cooperative cancellation and waits for the background loop to exit cleanly."""
        self._is_running = False
        self._cancel_event.set()
        if self._task and not self._task.done():
            logger.info("Stopping RSS background scheduler task...")
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            logger.info("RSS background scheduler task terminated gracefully.")
        self._task = None

    async def run_once(self) -> Dict[str, Any]:
        """
        Executes a single RSS ingestion cycle guarded by an in-process asyncio.Lock
        and a dedicated PostgreSQL advisory-lock connection.
        """
        if self._lock.locked():
            self._skipped_runs += 1
            logger.warning("Ingestion cycle already in progress locally; skipping duplicate run.")
            return {"status": "skipped", "reason": "Already running"}

        async with self._lock:
            start_time = datetime.now(timezone.utc)
            logger.info("Starting scheduled RSS ingestion cycle at %s...", start_time.isoformat())

            try:
                outcome = await asyncio.to_thread(self._execute_sync_ingestion)
                self._last_run_time = datetime.now(timezone.utc)
                elapsed = round((self._last_run_time - start_time).total_seconds(), 6)

                if outcome.status == "skipped_locked":
                    self._skipped_runs += 1
                    self._last_run_summary = {
                        "status": "skipped_locked",
                        "reason": outcome.reason or "Advisory lock held by another worker",
                        "feeds_attempted": 0,
                        "feeds_successful": 0,
                        "articles_inserted": 0,
                        "articles_skipped_duplicate": 0,
                        "feed_errors": 0,
                        "feed_retries": 0,
                        "elapsed_seconds": elapsed,
                    }
                    logger.info(
                        "Scheduled RSS ingestion skipped (distributed advisory lock held): %s",
                        self._last_run_summary["reason"],
                    )
                    return self._last_run_summary

                self._total_runs += 1
                summary = outcome.summary
                if outcome.status == "failed":
                    self._failed_runs += 1

                self._last_run_summary = {
                    "status": outcome.status,
                    "reason": outcome.reason,
                    "feeds_attempted": summary.feeds_attempted if summary else 0,
                    "feeds_successful": summary.feeds_successful if summary else 0,
                    "articles_inserted": summary.articles_inserted if summary else 0,
                    "articles_skipped_duplicate": summary.articles_skipped_duplicate if summary else 0,
                    "feed_errors": summary.feed_errors if summary else 0,
                    "feed_retries": summary.feed_retries if summary else 0,
                    "error_details": outcome.error_details,
                    "elapsed_seconds": elapsed,
                }
                logger.info(
                    "Scheduled RSS ingestion finished (status=%s): %d/%d feeds successful, "
                    "%d articles inserted, %d duplicates skipped, %d errors in %.3fs.",
                    outcome.status,
                    self._last_run_summary["feeds_successful"],
                    self._last_run_summary["feeds_attempted"],
                    self._last_run_summary["articles_inserted"],
                    self._last_run_summary["articles_skipped_duplicate"],
                    self._last_run_summary["feed_errors"],
                    elapsed,
                )
                return self._last_run_summary

            except asyncio.CancelledError:
                self._cancel_event.set()
                self._last_run_time = datetime.now(timezone.utc)
                self._last_run_summary = {
                    "status": "cancelled",
                    "reason": "Scheduler task cancelled",
                    "elapsed_seconds": round((self._last_run_time - start_time).total_seconds(), 6),
                }
                logger.warning("Scheduled RSS ingestion cycle cancelled.")
                raise

            except Exception as exc:
                self._total_runs += 1
                self._failed_runs += 1
                self._last_run_time = datetime.now(timezone.utc)
                self._last_run_summary = {
                    "status": "failed",
                    "error": str(exc),
                    "elapsed_seconds": round((self._last_run_time - start_time).total_seconds(), 6),
                }
                logger.error("Scheduled RSS ingestion failed with exception: %s", exc, exc_info=True)
                from app.services.error_monitoring import capture_exception
                capture_exception(
                    exc,
                    service="scheduler",
                    severity="critical",
                    error_code="RSS_SCHEDULER_RUN_FAILED",
                )
                return self._last_run_summary

    def _execute_sync_ingestion(self) -> SchedulerCycleOutcome:
        """
        Worker method running inside asyncio.to_thread.

        Lock Ownership Design (BUG-005 fix):
        - Acquires `pg_try_advisory_lock` on a DEDICATED standalone AUTOCOMMIT connection
          (`lock_conn = bind.connect().execution_options(isolation_level="AUTOCOMMIT")`),
          completely separate from the ORM `Session` used by `run_rss_ingestion`.
        - Per-feed `db.commit()` / `db.rollback()` NEVER touch `lock_conn`, preventing
          pooled-connection swap leaks.
        - On exit (success, error, or cancellation), explicitly unlocks on the EXACT same
          `lock_conn`. If unlock returns False or raises (e.g. broken socket), calls
          `lock_conn.invalidate()` before closing so the connection pool NEVER retains a
          dirty connection still holding an advisory lock.
        """
        if self._cancel_event.is_set():
            return SchedulerCycleOutcome(status="cancelled", reason="Cancelled before start")

        from app.core.tracing import trace_context

        with trace_context(service="scheduler"):
            return self._execute_sync_ingestion_traced()

    def _execute_sync_ingestion_traced(self) -> SchedulerCycleOutcome:
        db = self._session_factory()
        lock_conn = None
        lock_acquired = False
        is_postgres = False

        try:
            bind = db.get_bind()
            dialect = bind.dialect.name if bind is not None else ""
            is_postgres = dialect.startswith("postgresql")

            if is_postgres and bind is not None:
                lock_conn = bind.connect().execution_options(isolation_level="AUTOCOMMIT")
                lock_acquired = bool(
                    lock_conn.execute(
                        text("SELECT pg_try_advisory_lock(:key)"),
                        {"key": self._advisory_lock_key},
                    ).scalar()
                )
                if not lock_acquired:
                    logger.info(
                        "Another worker holds PostgreSQL advisory lock %d; skipping cycle.",
                        self._advisory_lock_key,
                    )
                    return SchedulerCycleOutcome(
                        status="skipped_locked",
                        reason="PostgreSQL advisory lock held by another active worker",
                    )

            summary = self._ingestion_fn(db=db)

            error_details = [
                f"{d.source_name}: {d.error}"
                for d in (summary.details or [])
                if getattr(d, "status", None) != "success" and getattr(d, "error", None)
            ]

            if summary.feeds_attempted == 0:
                return SchedulerCycleOutcome(
                    status="no_sources",
                    summary=summary,
                    reason="No active RSS feeds configured for collection",
                )
            if summary.feeds_successful == 0 and summary.feed_errors > 0:
                return SchedulerCycleOutcome(
                    status="failed",
                    summary=summary,
                    reason="All configured RSS feeds failed during collection",
                    error_details=error_details,
                )
            if summary.feed_errors > 0:
                return SchedulerCycleOutcome(
                    status="partial_failure",
                    summary=summary,
                    reason=f"{summary.feed_errors} of {summary.feeds_attempted} feeds failed",
                    error_details=error_details,
                )
            return SchedulerCycleOutcome(status="success", summary=summary)

        finally:
            try:
                db.close()
            except Exception as close_exc:
                logger.warning("Error closing ingestion DB session: %s", close_exc)

            if lock_conn is not None:
                unlocked = False
                if is_postgres and lock_acquired:
                    try:
                        unlocked = bool(
                            lock_conn.execute(
                                text("SELECT pg_advisory_unlock(:key)"),
                                {"key": self._advisory_lock_key},
                            ).scalar()
                        )
                        if not unlocked:
                            logger.error(
                                "pg_advisory_unlock(%d) returned False; invalidating connection to prevent pool lock leak.",
                                self._advisory_lock_key,
                            )
                            lock_conn.invalidate()
                    except Exception as unlock_exc:
                        logger.error(
                            "Failed to release PostgreSQL advisory lock %d (%s); invalidating connection so server drops lock.",
                            self._advisory_lock_key,
                            unlock_exc,
                        )
                        try:
                            lock_conn.invalidate()
                        except Exception:
                            pass
                try:
                    lock_conn.close()
                except Exception as conn_close_exc:
                    logger.warning("Error closing advisory lock connection: %s", conn_close_exc)

    async def _run_loop(self) -> None:
        """Continuous interval loop for the scheduler."""
        if self.initial_delay_seconds > 0:
            try:
                await asyncio.sleep(self.initial_delay_seconds)
            except asyncio.CancelledError:
                return

        while self._is_running:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                break
            except Exception as loop_exc:
                logger.error("Unexpected error in RSS scheduler loop: %s", loop_exc)

            interval_seconds = max(60, self.interval_minutes * 60)
            try:
                await asyncio.sleep(interval_seconds)
            except asyncio.CancelledError:
                break


# Global scheduler instance
_rss_scheduler: Optional[RSSBackgroundScheduler] = None


def get_rss_scheduler() -> RSSBackgroundScheduler:
    """Returns the singleton RSS background scheduler."""
    global _rss_scheduler
    if _rss_scheduler is None:
        _rss_scheduler = RSSBackgroundScheduler()
    return _rss_scheduler
