"""
Centralized Error Monitoring Service.

Provides:
- Traceback frame & source location extraction (file, function, line number)
- Deterministic SHA-256 error fingerprinting & message normalization
- Concurrency-safe database persistence (PostgreSQL atomic upsert + FOR UPDATE, SQLite retry/lock)
- Automatic reopening of resolved issues with automated ErrorStatusHistory audit entries
- Bounded background ingestion queue with retries, recursion guard, and structured fallback logging
- Critical error alerting with per-fingerprint deduplication and cooldown windows
- Configurable retention & cleanup with dry-run support
- Admin query analytics (summary, trends, services, issues, occurrences, status/notes)
- Sanitized JSON & Markdown diagnostic exports
- Unified component health reporting (DB, Qdrant, RSS scheduler, error pipeline, alerts)
"""

from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import functools
import hashlib
import json
import logging
import os
from pathlib import Path
import queue
import re
import threading
import time
import traceback
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from sqlalchemy import case, delete, func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.redaction import (
    redact_secrets,
    redact_value,
    sanitize_stack_trace,
    sanitize_untrusted_text,
)
from app.core.tracing import get_current_service, get_current_trace_user_id, get_request_id
from app.db.session import SessionLocal
from app.models.admin import AdminAuditLog
from app.models.error_monitoring import (
    ERROR_ISSUE_STATUSES,
    ERROR_SERVICES,
    ERROR_SEVERITIES,
    ErrorIssue,
    ErrorOccurrence,
    ErrorStatusHistory,
)
from app.models.user import User

logger = logging.getLogger("parallax.error_monitoring")
fallback_logger = logging.getLogger("parallax.error_fallback")
alert_logger = logging.getLogger("parallax.alerts")

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SEVERITY_RANK: Dict[str, int] = {
    "debug": 1,
    "info": 2,
    "warning": 3,
    "error": 4,
    "critical": 5,
}

# Normalization regexes for stable fingerprinting
_UUID_RE = re.compile(
    r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"
)
_ISO_TS_RE = re.compile(
    r"\b\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?\b"
)
_HEX_RE = re.compile(r"\b0x[0-9a-fA-F]+\b")
_IPV4_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_INT_RE = re.compile(r"\b\d+\b")
_WS_RE = re.compile(r"\s+")

# Thread-local guard preventing infinite recursive error capture
_capture_guard = threading.local()
# Lightweight process-level lock used only for SQLite concurrent upsert serialization
_sqlite_upsert_lock = threading.Lock()


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _normalize_service(service: Optional[str]) -> str:
    val = (service or get_current_service() or "unknown").strip().lower()
    return val if val in ERROR_SERVICES else "unknown"


def _normalize_severity(severity: Optional[str]) -> str:
    val = (severity or "error").strip().lower()
    return val if val in ERROR_SEVERITIES else "error"


def _relative_source_path(filename: Optional[str]) -> Optional[str]:
    if not filename:
        return None
    raw = str(filename).replace("\\", "/")
    try:
        p = Path(filename).resolve()
        rel = p.relative_to(_REPO_ROOT)
        return rel.as_posix()
    except Exception:
        pass
    # Trim leading slashes or site-packages noise while keeping readability
    if "/app/" in raw:
        return "app/" + raw.split("/app/", 1)[1]
    return sanitize_untrusted_text(raw, max_length=512, strip_html=True)


def extract_source_location(
    exc: BaseException,
) -> Tuple[Optional[str], Optional[str], Optional[int], Optional[str]]:
    """
    Extract (source_file, function_name, line_number, sanitized_stack_trace) from an exception.
    Prefers the deepest application frame under `app/` (excluding this monitoring module).
    """
    tb = exc.__traceback__
    source_file: Optional[str] = None
    function_name: Optional[str] = None
    line_number: Optional[int] = None

    if tb is not None:
        frames = traceback.extract_tb(tb)
        chosen = None
        for frame in reversed(frames):
            rel = _relative_source_path(frame.filename) or ""
            if rel.startswith("app/") and rel != "app/services/error_monitoring.py":
                chosen = (rel, frame.name, frame.lineno)
                break
        if chosen is None and frames:
            for frame in reversed(frames):
                rel = _relative_source_path(frame.filename) or ""
                if "site-packages" not in rel and "error_monitoring.py" not in rel:
                    chosen = (rel, frame.name, frame.lineno)
                    break
        if chosen is None and frames:
            last = frames[-1]
            chosen = (_relative_source_path(last.filename), last.name, last.lineno)
        if chosen is not None:
            source_file, function_name, line_number = chosen

    raw_tb = "".join(traceback.format_exception(type(exc), exc, tb))
    sanitized_tb = sanitize_stack_trace(raw_tb)
    return source_file, function_name, line_number, sanitized_tb


def normalize_message_for_fingerprint(message: str) -> str:
    """Replace volatile identifiers (UUIDs, timestamps, numbers, IPs, hex pointers) for stable grouping."""
    text = redact_secrets(message or "")
    text = _UUID_RE.sub("<uuid>", text)
    text = _ISO_TS_RE.sub("<ts>", text)
    text = _HEX_RE.sub("<hex>", text)
    text = _IPV4_RE.sub("<ip>", text)
    text = _INT_RE.sub("<num>", text)
    text = _WS_RE.sub(" ", text).strip().lower()
    return text[:240]


def compute_error_fingerprint(
    *,
    service: str,
    exception_type: str,
    source_file: Optional[str] = None,
    function_name: Optional[str] = None,
    message: str = "",
    error_code: Optional[str] = None,
) -> str:
    """Compute a deterministic 64-char SHA-256 fingerprint for grouping identical errors."""
    norm_msg = normalize_message_for_fingerprint(message)
    parts = [
        _normalize_service(service),
        (exception_type or "Exception").strip(),
        (error_code or "").strip(),
        (source_file or "").strip(),
        (function_name or "").strip(),
        norm_msg,
    ]
    payload = "|".join(parts).encode("utf-8", errors="replace")
    return hashlib.sha256(payload).hexdigest()


@dataclass
class ErrorEventPayload:
    """Normalized, sanitized error event ready for database persistence or fallback logging."""

    service: str
    severity: str
    exception_type: str
    message: str
    error_code: Optional[str] = None
    source_file: Optional[str] = None
    function_name: Optional[str] = None
    line_number: Optional[int] = None
    stack_trace: Optional[str] = None
    request_id: Optional[str] = None
    http_method: Optional[str] = None
    http_path: Optional[str] = None
    http_status: Optional[int] = None
    user_id: Optional[int] = None
    release: Optional[str] = None
    environment: Optional[str] = None
    context: Optional[Dict[str, Any]] = None
    occurred_at: datetime = field(default_factory=_utc_now)
    fingerprint: str = ""

    def __post_init__(self) -> None:
        self.service = _normalize_service(self.service)
        self.severity = _normalize_severity(self.severity)
        self.exception_type = sanitize_untrusted_text(
            self.exception_type or "Exception", max_length=150, strip_html=True
        ) or "Exception"
        self.message = sanitize_untrusted_text(
            self.message or self.exception_type, max_length=2000, strip_html=True
        ) or self.exception_type
        self.error_code = (
            sanitize_untrusted_text(self.error_code, max_length=100, strip_html=True)
            if self.error_code
            else None
        )
        self.source_file = (
            sanitize_untrusted_text(self.source_file, max_length=512, strip_html=True)
            if self.source_file
            else None
        )
        self.function_name = (
            sanitize_untrusted_text(self.function_name, max_length=255, strip_html=True)
            if self.function_name
            else None
        )
        self.stack_trace = sanitize_stack_trace(self.stack_trace)
        self.request_id = (
            sanitize_untrusted_text(self.request_id, max_length=64, strip_html=True)
            if self.request_id
            else get_request_id()
        )
        self.http_method = (
            sanitize_untrusted_text(self.http_method, max_length=16, strip_html=True).upper()
            if self.http_method
            else None
        )
        self.http_path = (
            sanitize_untrusted_text(self.http_path, max_length=512, strip_html=True)
            if self.http_path
            else None
        )
        self.release = (
            sanitize_untrusted_text(self.release, max_length=64, strip_html=True)
            if self.release
            else settings.effective_release
        )
        self.environment = (
            sanitize_untrusted_text(self.environment, max_length=32, strip_html=True)
            if self.environment
            else settings.ENVIRONMENT
        )
        self.context = redact_value(self.context) if self.context else None
        self.occurred_at = _ensure_utc(self.occurred_at) or _utc_now()
        if not self.fingerprint:
            self.fingerprint = compute_error_fingerprint(
                service=self.service,
                exception_type=self.exception_type,
                source_file=self.source_file,
                function_name=self.function_name,
                message=self.message,
                error_code=self.error_code,
            )

    @property
    def title(self) -> str:
        first_line = self.message.splitlines()[0] if self.message else self.exception_type
        raw = f"{self.exception_type}: {first_line}" if not first_line.startswith(self.exception_type) else first_line
        return raw[:300]

    def to_fallback_dict(self) -> Dict[str, Any]:
        return {
            "event": "error_monitoring_fallback",
            "timestamp": self.occurred_at.isoformat(),
            "fingerprint": self.fingerprint,
            "service": self.service,
            "severity": self.severity,
            "error_code": self.error_code,
            "exception_type": self.exception_type,
            "message": self.message,
            "source_file": self.source_file,
            "function_name": self.function_name,
            "line_number": self.line_number,
            "request_id": self.request_id,
            "http_method": self.http_method,
            "http_path": self.http_path,
            "http_status": self.http_status,
            "release": self.release,
            "environment": self.environment,
        }


# ---------------------------------------------------------------------------
# Critical Error Alert Manager (Deduplication + Cooldown)
# ---------------------------------------------------------------------------


class ErrorAlertManager:
    """Deduplicates critical error alerts per fingerprint using a configurable cooldown window."""

    def __init__(self, cooldown_seconds: Optional[int] = None) -> None:
        self._lock = threading.Lock()
        self._cooldown_override = cooldown_seconds
        self._last_alerted: Dict[str, float] = {}
        self.total_alerts_dispatched: int = 0
        self.total_alerts_deduplicated: int = 0
        self.recent_alerts: Deque[Dict[str, Any]] = deque(maxlen=100)

    @property
    def cooldown_seconds(self) -> int:
        if self._cooldown_override is not None:
            return self._cooldown_override
        return max(1, int(settings.ERROR_ALERT_COOLDOWN_SECONDS))

    def reset(self) -> None:
        with self._lock:
            self._last_alerted.clear()
            self.total_alerts_dispatched = 0
            self.total_alerts_deduplicated = 0
            self.recent_alerts.clear()

    def evaluate_and_dispatch(
        self,
        *,
        event: ErrorEventPayload,
        issue_id: Optional[int],
        reopened: bool = False,
        occurrence_count: int = 1,
        now_monotonic: Optional[float] = None,
    ) -> bool:
        """
        Evaluate whether an alert should fire for this event.
        Alerts fire for `critical` severity or automated reopening of `error`/`critical` issues,
        subject to per-fingerprint cooldown deduplication.
        Returns True if dispatched, False if suppressed/not alertable.
        """
        should_alert = event.severity == "critical" or (
            reopened and event.severity in ("error", "critical")
        )
        if not should_alert:
            return False

        now = time.monotonic() if now_monotonic is None else now_monotonic
        cooldown = self.cooldown_seconds

        with self._lock:
            last_ts = self._last_alerted.get(event.fingerprint)
            if last_ts is not None and (now - last_ts) < cooldown:
                self.total_alerts_deduplicated += 1
                return False

            self._last_alerted[event.fingerprint] = now
            self.total_alerts_dispatched += 1
            alert_payload = {
                "timestamp": _utc_now().isoformat(),
                "alert_type": "issue_reopened" if reopened else "critical_error",
                "issue_id": issue_id,
                "fingerprint": event.fingerprint,
                "service": event.service,
                "severity": event.severity,
                "exception_type": event.exception_type,
                "message": event.message[:300],
                "source_file": event.source_file,
                "function_name": event.function_name,
                "line_number": event.line_number,
                "request_id": event.request_id,
                "occurrence_count": occurrence_count,
                "release": event.release,
                "environment": event.environment,
            }
            self.recent_alerts.append(alert_payload)

        alert_logger.critical(json.dumps(alert_payload, ensure_ascii=False))
        self._maybe_send_webhook(alert_payload)
        return True

    def _maybe_send_webhook(self, payload: Dict[str, Any]) -> None:
        webhook_url = (settings.ERROR_ALERT_WEBHOOK_URL or "").strip()
        if not webhook_url:
            return
        try:
            import httpx
            from app.services.rss_ingestion import validate_outbound_url

            validate_outbound_url(webhook_url)
            with httpx.Client(timeout=3.0, follow_redirects=False) as client:
                client.post(webhook_url, json=payload)
        except Exception as exc:
            # Never recurse back into error monitoring from alert delivery
            fallback_logger.warning(
                "Error alert webhook delivery failed: %s",
                redact_secrets(str(exc)),
            )

    def snapshot(self, now_monotonic: Optional[float] = None) -> Dict[str, int]:
        now = time.monotonic() if now_monotonic is None else now_monotonic
        cooldown = self.cooldown_seconds
        with self._lock:
            active = sum(1 for ts in self._last_alerted.values() if (now - ts) < cooldown)
            return {
                "active_cooldown_fingerprints": active,
                "total_alerts_dispatched": self.total_alerts_dispatched,
                "total_alerts_deduplicated": self.total_alerts_deduplicated,
            }


error_alert_manager = ErrorAlertManager()


# ---------------------------------------------------------------------------
# Concurrency-Safe Database Persistence
# ---------------------------------------------------------------------------


def _escalate_severity(existing: str, incoming: str) -> str:
    if _SEVERITY_RANK.get(incoming, 0) > _SEVERITY_RANK.get(existing, 0):
        return incoming
    return existing


def _persist_event_in_session(
    db: Session,
    event: ErrorEventPayload,
) -> Tuple[ErrorIssue, ErrorOccurrence, bool]:
    """
    Persist an ErrorEventPayload into `error_issues` + `error_occurrences` (and
    `error_status_history` on automated reopen) inside `db`.
    Returns `(issue, occurrence, reopened)`.
    """
    dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
    now = event.occurred_at
    reopened = False
    issue: Optional[ErrorIssue] = None

    if dialect == "postgresql":
        # Step 1: Concurrency-safe insert-or-ignore on unique fingerprint
        insert_stmt = (
            pg_insert(ErrorIssue)
            .values(
                fingerprint=event.fingerprint,
                service=event.service,
                severity=event.severity,
                status="open",
                error_code=event.error_code,
                exception_type=event.exception_type,
                title=event.title,
                sanitized_message=event.message,
                source_file=event.source_file,
                function_name=event.function_name,
                line_number=event.line_number,
                release=event.release,
                environment=event.environment,
                occurrence_count=1,
                reopened_count=0,
                first_seen_at=now,
                last_seen_at=now,
                resolved_at=None,
                last_request_id=event.request_id,
                latest_stack_trace=event.stack_trace,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(index_elements=["fingerprint"])
            .returning(ErrorIssue.id)
        )
        inserted_id = db.execute(insert_stmt).scalar_one_or_none()
        if inserted_id is not None:
            issue = db.execute(
                select(ErrorIssue).where(ErrorIssue.id == inserted_id)
            ).scalar_one()
        else:
            # Row already exists — lock row with FOR UPDATE so concurrent increments
            # and resolved->reopened transitions are strictly serialized.
            issue = db.execute(
                select(ErrorIssue)
                .where(ErrorIssue.fingerprint == event.fingerprint)
                .with_for_update()
            ).scalar_one()
            issue.occurrence_count = (issue.occurrence_count or 0) + 1
            issue.last_seen_at = now
            issue.updated_at = now
            issue.sanitized_message = event.message
            issue.severity = _escalate_severity(issue.severity, event.severity)
            if event.request_id:
                issue.last_request_id = event.request_id
            if event.stack_trace:
                issue.latest_stack_trace = event.stack_trace
            if event.release:
                issue.release = event.release
            if event.error_code:
                issue.error_code = event.error_code
            if event.source_file and not issue.source_file:
                issue.source_file = event.source_file
            if event.function_name and not issue.function_name:
                issue.function_name = event.function_name
            if event.line_number is not None and issue.line_number is None:
                issue.line_number = event.line_number

            if issue.status == "resolved":
                issue.status = "reopened"
                issue.reopened_count = (issue.reopened_count or 0) + 1
                issue.resolved_at = None
                reopened = True
                db.add(
                    ErrorStatusHistory(
                        issue_id=issue.id,
                        from_status="resolved",
                        to_status="reopened",
                        changed_by_user_id=None,
                        changed_by_email=None,
                        note=f"Automatically reopened after error recurrence (request_id={event.request_id or 'n/a'}).",
                        is_automated=True,
                        created_at=now,
                    )
                )
    else:
        # SQLite / generic dialect upsert (caller holds _sqlite_upsert_lock across commit)
        issue = db.execute(
            select(ErrorIssue).where(ErrorIssue.fingerprint == event.fingerprint)
        ).scalar_one_or_none()
        if issue is None:
            issue = ErrorIssue(
                fingerprint=event.fingerprint,
                service=event.service,
                severity=event.severity,
                status="open",
                error_code=event.error_code,
                exception_type=event.exception_type,
                title=event.title,
                sanitized_message=event.message,
                source_file=event.source_file,
                function_name=event.function_name,
                line_number=event.line_number,
                release=event.release,
                environment=event.environment,
                occurrence_count=1,
                reopened_count=0,
                first_seen_at=now,
                last_seen_at=now,
                resolved_at=None,
                last_request_id=event.request_id,
                latest_stack_trace=event.stack_trace,
                created_at=now,
                updated_at=now,
            )
            db.add(issue)
            db.flush()
        else:
            issue.occurrence_count = (issue.occurrence_count or 0) + 1
            issue.last_seen_at = now
            issue.updated_at = now
            issue.sanitized_message = event.message
            issue.severity = _escalate_severity(issue.severity, event.severity)
            if event.request_id:
                issue.last_request_id = event.request_id
            if event.stack_trace:
                issue.latest_stack_trace = event.stack_trace
            if event.release:
                issue.release = event.release
            if event.error_code:
                issue.error_code = event.error_code
            if event.source_file and not issue.source_file:
                issue.source_file = event.source_file
            if event.function_name and not issue.function_name:
                issue.function_name = event.function_name
            if event.line_number is not None and issue.line_number is None:
                issue.line_number = event.line_number

            if issue.status == "resolved":
                issue.status = "reopened"
                issue.reopened_count = (issue.reopened_count or 0) + 1
                issue.resolved_at = None
                reopened = True
                db.add(
                    ErrorStatusHistory(
                        issue_id=issue.id,
                        from_status="resolved",
                        to_status="reopened",
                        changed_by_user_id=None,
                        changed_by_email=None,
                        note=f"Automatically reopened after error recurrence (request_id={event.request_id or 'n/a'}).",
                        is_automated=True,
                        created_at=now,
                    )
                )
            db.flush()

    context_str = (
        json.dumps(event.context, ensure_ascii=False, default=str)
        if event.context is not None
        else None
    )
    occurrence = ErrorOccurrence(
        issue_id=issue.id,
        request_id=event.request_id,
        severity=event.severity,
        service=event.service,
        error_code=event.error_code,
        exception_type=event.exception_type,
        sanitized_message=event.message,
        stack_trace=event.stack_trace,
        source_file=event.source_file,
        function_name=event.function_name,
        line_number=event.line_number,
        http_method=event.http_method,
        http_path=event.http_path,
        http_status=event.http_status,
        user_id=event.user_id,
        release=event.release,
        environment=event.environment,
        context_json=context_str,
        occurred_at=now,
    )
    db.add(occurrence)
    db.flush()
    return issue, occurrence, reopened


def _emit_fallback_log(event: ErrorEventPayload, reason: str) -> None:
    payload = event.to_fallback_dict()
    payload["fallback_reason"] = redact_secrets(reason)[:300]
    fallback_logger.error(json.dumps(payload, ensure_ascii=False, default=str))


def record_error_sync(
    event: ErrorEventPayload,
    *,
    db: Optional[Session] = None,
    session_factory: Optional[Callable[[], Session]] = None,
    max_retries: int = 2,
    alert_manager: Optional[ErrorAlertManager] = None,
) -> Optional[Dict[str, Any]]:
    """
    Persist an ErrorEventPayload synchronously with retries and structured fallback logging.
    When `db` is None, opens an independent transaction via `session_factory` (default `SessionLocal`).
    Protected by a thread-local recursion guard so logging failures can never loop infinitely.
    """
    if getattr(_capture_guard, "active", False):
        return None

    _capture_guard.active = True
    alerts = alert_manager or error_alert_manager
    try:
        last_exc: Optional[Exception] = None
        for attempt in range(max(1, max_retries + 1)):
            if db is not None:
                dialect = db.bind.dialect.name if db.bind is not None else "sqlite"
                try:
                    if dialect != "postgresql":
                        with _sqlite_upsert_lock:
                            with db.begin_nested():
                                issue, occurrence, reopened = _persist_event_in_session(db, event)
                            db.commit()
                    else:
                        with db.begin_nested():
                            issue, occurrence, reopened = _persist_event_in_session(db, event)
                        db.commit()
                    alerts.evaluate_and_dispatch(
                        event=event,
                        issue_id=issue.id,
                        reopened=reopened,
                        occurrence_count=issue.occurrence_count,
                    )
                    return {
                        "issue_id": issue.id,
                        "occurrence_id": occurrence.id,
                        "fingerprint": issue.fingerprint,
                        "status": issue.status,
                        "occurrence_count": issue.occurrence_count,
                        "reopened": reopened,
                    }
                except (IntegrityError, OperationalError) as exc:
                    last_exc = exc
                    if attempt < max_retries:
                        time.sleep(0.02 * (attempt + 1))
                        continue
                except Exception as exc:
                    last_exc = exc
                    break
            else:
                factory = session_factory or SessionLocal
                local_db: Optional[Session] = None
                try:
                    local_db = factory()
                    dialect = local_db.bind.dialect.name if local_db.bind is not None else "sqlite"
                    if dialect != "postgresql":
                        with _sqlite_upsert_lock:
                            issue, occurrence, reopened = _persist_event_in_session(local_db, event)
                            local_db.commit()
                    else:
                        issue, occurrence, reopened = _persist_event_in_session(local_db, event)
                        local_db.commit()
                    result = {
                        "issue_id": issue.id,
                        "occurrence_id": occurrence.id,
                        "fingerprint": issue.fingerprint,
                        "status": issue.status,
                        "occurrence_count": issue.occurrence_count,
                        "reopened": reopened,
                    }
                    alerts.evaluate_and_dispatch(
                        event=event,
                        issue_id=result["issue_id"],
                        reopened=reopened,
                        occurrence_count=result["occurrence_count"],
                    )
                    return result
                except (IntegrityError, OperationalError) as exc:
                    last_exc = exc
                    if local_db is not None:
                        try:
                            local_db.rollback()
                        except Exception:
                            pass
                    if attempt < max_retries:
                        time.sleep(0.02 * (attempt + 1))
                        continue
                except Exception as exc:
                    last_exc = exc
                    if local_db is not None:
                        try:
                            local_db.rollback()
                        except Exception:
                            pass
                    break
                finally:
                    if local_db is not None:
                        try:
                            local_db.close()
                        except Exception:
                            pass

        # Database unavailable or write exhausted retries -> structured fallback log
        _error_pipeline.record_fallback()
        _emit_fallback_log(event, str(last_exc or "unknown_persistence_error"))
        alerts.evaluate_and_dispatch(
            event=event,
            issue_id=None,
            reopened=False,
            occurrence_count=1,
        )
        return None
    finally:
        _capture_guard.active = False


# ---------------------------------------------------------------------------
# Bounded Background Error Pipeline
# ---------------------------------------------------------------------------


class ErrorMonitoringPipeline:
    """
    Bounded in-process queue + single background worker thread that persists error events
    in independent database transactions without blocking normal HTTP requests.
    """

    def __init__(
        self,
        *,
        maxsize: Optional[int] = None,
        session_factory: Optional[Callable[[], Session]] = None,
    ) -> None:
        self._maxsize = max(10, maxsize or settings.ERROR_QUEUE_MAXSIZE)
        self._queue: queue.Queue[Optional[ErrorEventPayload]] = queue.Queue(maxsize=self._maxsize)
        self._session_factory = session_factory
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self.dropped_events: int = 0
        self.fallback_logged_events: int = 0
        self.processed_events: int = 0

    def record_fallback(self) -> None:
        with self._lock:
            self.fallback_logged_events += 1

    def start(self) -> None:
        if not settings.ERROR_MONITORING_ENABLED:
            return
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = threading.Thread(
                target=self._worker_loop,
                name="parallax-error-monitor-worker",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        with self._lock:
            thread = self._thread
            self._stop_event.set()
            if thread is None:
                return
        try:
            self._queue.put_nowait(None)
        except queue.Full:
            pass
        thread.join(timeout=timeout)
        with self._lock:
            if not thread.is_alive():
                self._thread = None

    def flush(self, timeout: float = 3.0) -> bool:
        """Wait up to `timeout` seconds for queued events to drain."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._queue.empty():
                return True
            time.sleep(0.02)
        return self._queue.empty()

    def enqueue(self, event: ErrorEventPayload) -> bool:
        """Non-blocking enqueue; falls back to structured logging if queue is full or disabled."""
        if not settings.ERROR_MONITORING_ENABLED:
            return False
        if getattr(_capture_guard, "active", False):
            return False

        # Ensure worker is running if invoked outside lifespan
        if self._thread is None or not self._thread.is_alive():
            self.start()

        try:
            self._queue.put_nowait(event)
            return True
        except queue.Full:
            with self._lock:
                self.dropped_events += 1
                self.fallback_logged_events += 1
            _emit_fallback_log(event, "error_queue_full")
            return False

    def _worker_loop(self) -> None:
        while not self._stop_event.is_set() or not self._queue.empty():
            try:
                item = self._queue.get(timeout=0.25)
            except queue.Empty:
                continue
            try:
                if item is None:
                    if self._stop_event.is_set():
                        break
                    continue
                record_error_sync(
                    item,
                    session_factory=self._session_factory,
                    max_retries=2,
                )
                with self._lock:
                    self.processed_events += 1
            except Exception as exc:
                self.record_fallback()
                fallback_logger.error(
                    "Error monitoring worker unexpected failure: %s",
                    redact_secrets(str(exc)),
                )
            finally:
                self._queue.task_done()

    def stats(self) -> Dict[str, Any]:
        with self._lock:
            worker_alive = self._thread is not None and self._thread.is_alive()
            qsize = self._queue.qsize()
            return {
                "healthy": worker_alive or not settings.ERROR_MONITORING_ENABLED,
                "queue_size": qsize,
                "queue_maxsize": self._maxsize,
                "dropped_events": self.dropped_events,
                "fallback_logged_events": self.fallback_logged_events,
                "worker_alive": worker_alive,
            }


_error_pipeline = ErrorMonitoringPipeline()


def get_error_pipeline() -> ErrorMonitoringPipeline:
    return _error_pipeline


# ---------------------------------------------------------------------------
# High-Level Service Capture Helpers (Non-Intrusive Hooks)
# ---------------------------------------------------------------------------


def build_event_from_exception(
    exc: BaseException,
    *,
    service: str = "api",
    severity: str = "error",
    error_code: Optional[str] = None,
    request_id: Optional[str] = None,
    http_method: Optional[str] = None,
    http_path: Optional[str] = None,
    http_status: Optional[int] = None,
    user_id: Optional[int] = None,
    context: Optional[Dict[str, Any]] = None,
) -> ErrorEventPayload:
    source_file, function_name, line_number, stack_trace = extract_source_location(exc)
    return ErrorEventPayload(
        service=service,
        severity=severity,
        error_code=error_code,
        exception_type=type(exc).__name__,
        message=str(exc) or type(exc).__name__,
        source_file=source_file,
        function_name=function_name,
        line_number=line_number,
        stack_trace=stack_trace,
        request_id=request_id or get_request_id(),
        http_method=http_method,
        http_path=http_path,
        http_status=http_status,
        user_id=user_id if user_id is not None else get_current_trace_user_id(),
        context=context,
    )


def capture_exception(
    exc: BaseException,
    *,
    service: str = "api",
    severity: str = "error",
    error_code: Optional[str] = None,
    request_id: Optional[str] = None,
    http_method: Optional[str] = None,
    http_path: Optional[str] = None,
    http_status: Optional[int] = None,
    user_id: Optional[int] = None,
    context: Optional[Dict[str, Any]] = None,
    sync: bool = False,
    db: Optional[Session] = None,
) -> Optional[Dict[str, Any]]:
    """
    Safely capture an exception into centralized error monitoring.
    Never raises an exception back to the caller.
    """
    if not settings.ERROR_MONITORING_ENABLED:
        return None
    if getattr(_capture_guard, "active", False):
        return None
    try:
        event = build_event_from_exception(
            exc,
            service=service,
            severity=severity,
            error_code=error_code,
            request_id=request_id,
            http_method=http_method,
            http_path=http_path,
            http_status=http_status,
            user_id=user_id,
            context=context,
        )
        if sync or db is not None:
            return record_error_sync(event, db=db)
        _error_pipeline.enqueue(event)
        return {"fingerprint": event.fingerprint, "queued": True}
    except Exception:
        return None


def capture_message(
    message: str,
    *,
    service: str = "api",
    severity: str = "error",
    exception_type: str = "ApplicationError",
    error_code: Optional[str] = None,
    source_file: Optional[str] = None,
    function_name: Optional[str] = None,
    line_number: Optional[int] = None,
    request_id: Optional[str] = None,
    context: Optional[Dict[str, Any]] = None,
    sync: bool = False,
    db: Optional[Session] = None,
) -> Optional[Dict[str, Any]]:
    """Capture a structured non-exception operational error (e.g., degraded provider or failed delivery)."""
    if not settings.ERROR_MONITORING_ENABLED:
        return None
    if getattr(_capture_guard, "active", False):
        return None
    try:
        event = ErrorEventPayload(
            service=service,
            severity=severity,
            exception_type=exception_type,
            message=message,
            error_code=error_code,
            source_file=source_file,
            function_name=function_name,
            line_number=line_number,
            request_id=request_id or get_request_id(),
            user_id=get_current_trace_user_id(),
            context=context,
        )
        if sync or db is not None:
            return record_error_sync(event, db=db)
        _error_pipeline.enqueue(event)
        return {"fingerprint": event.fingerprint, "queued": True}
    except Exception:
        return None


def capture_service_errors(
    service: str,
    *,
    error_code: Optional[str] = None,
    severity: str = "error",
):
    """
    Non-intrusive decorator for service methods.
    Captures unexpected non-HTTP exceptions into centralized error monitoring
    and immediately re-raises without altering business logic.
    """

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                from fastapi import HTTPException

                if not isinstance(exc, HTTPException):
                    capture_exception(
                        exc,
                        service=service,
                        severity=severity,
                        error_code=error_code,
                    )
                raise

        return wrapper

    return decorator


# ---------------------------------------------------------------------------
# Retention & Cleanup (with Dry-Run Support)
# ---------------------------------------------------------------------------


def cleanup_old_error_records(
    db: Session,
    *,
    retention_days: Optional[int] = None,
    dry_run: bool = True,
) -> Dict[str, Any]:
    """
    Prune old `error_occurrences` and closed (`resolved`/`ignored`) `error_issues`
    older than `retention_days`. Supports `dry_run=True` for safe verification.
    """
    days = max(1, int(retention_days if retention_days is not None else settings.ERROR_RETENTION_DAYS))
    cutoff = _utc_now() - timedelta(days=days)

    occ_count = (
        db.execute(
            select(func.count(ErrorOccurrence.id)).where(ErrorOccurrence.occurred_at < cutoff)
        ).scalar()
        or 0
    )
    issue_count = (
        db.execute(
            select(func.count(ErrorIssue.id)).where(
                ErrorIssue.status.in_(("resolved", "ignored")),
                ErrorIssue.last_seen_at < cutoff,
            )
        ).scalar()
        or 0
    )

    if dry_run:
        return {
            "dry_run": True,
            "retention_days": days,
            "cutoff": cutoff.isoformat(),
            "occurrences_eligible": int(occ_count),
            "issues_eligible": int(issue_count),
            "occurrences_deleted": 0,
            "issues_deleted": 0,
        }

    del_occ = db.execute(
        delete(ErrorOccurrence).where(ErrorOccurrence.occurred_at < cutoff)
    ).rowcount or 0
    del_issues = db.execute(
        delete(ErrorIssue).where(
            ErrorIssue.status.in_(("resolved", "ignored")),
            ErrorIssue.last_seen_at < cutoff,
        )
    ).rowcount or 0
    db.commit()

    return {
        "dry_run": False,
        "retention_days": days,
        "cutoff": cutoff.isoformat(),
        "occurrences_eligible": int(occ_count),
        "issues_eligible": int(issue_count),
        "occurrences_deleted": int(del_occ),
        "issues_deleted": int(del_issues),
    }


# ---------------------------------------------------------------------------
# Admin Queries, Workflow Updates, Exports & Unified Health
# ---------------------------------------------------------------------------


def _parse_context_json(raw: Optional[str]) -> Optional[Dict[str, Any]]:
    if not raw:
        return None
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return redact_value(parsed)
    except Exception:
        pass
    return None


def serialize_occurrence(occ: ErrorOccurrence) -> Dict[str, Any]:
    return {
        "id": occ.id,
        "issue_id": occ.issue_id,
        "request_id": occ.request_id,
        "severity": occ.severity,
        "service": occ.service,
        "error_code": occ.error_code,
        "exception_type": occ.exception_type,
        "sanitized_message": redact_secrets(occ.sanitized_message),
        "stack_trace": sanitize_stack_trace(occ.stack_trace),
        "source_file": occ.source_file,
        "function_name": occ.function_name,
        "line_number": occ.line_number,
        "http_method": occ.http_method,
        "http_path": occ.http_path,
        "http_status": occ.http_status,
        "user_id": occ.user_id,
        "release": occ.release,
        "environment": occ.environment,
        "context_json": _parse_context_json(occ.context_json),
        "occurred_at": _ensure_utc(occ.occurred_at),
    }


def serialize_issue_summary(issue: ErrorIssue) -> Dict[str, Any]:
    return {
        "id": issue.id,
        "fingerprint": issue.fingerprint,
        "service": issue.service,
        "severity": issue.severity,
        "status": issue.status,
        "error_code": issue.error_code,
        "exception_type": issue.exception_type,
        "title": redact_secrets(issue.title),
        "sanitized_message": redact_secrets(issue.sanitized_message),
        "source_file": issue.source_file,
        "function_name": issue.function_name,
        "line_number": issue.line_number,
        "release": issue.release,
        "environment": issue.environment,
        "occurrence_count": issue.occurrence_count,
        "reopened_count": issue.reopened_count,
        "first_seen_at": _ensure_utc(issue.first_seen_at),
        "last_seen_at": _ensure_utc(issue.last_seen_at),
        "resolved_at": _ensure_utc(issue.resolved_at),
        "last_request_id": issue.last_request_id,
    }


def serialize_status_history(entry: ErrorStatusHistory) -> Dict[str, Any]:
    return {
        "id": entry.id,
        "issue_id": entry.issue_id,
        "from_status": entry.from_status,
        "to_status": entry.to_status,
        "changed_by_user_id": entry.changed_by_user_id,
        "changed_by_email": entry.changed_by_email,
        "note": redact_secrets(entry.note) if entry.note else None,
        "is_automated": bool(entry.is_automated),
        "created_at": _ensure_utc(entry.created_at),
    }


def get_error_summary(db: Session, *, hours: int = 24) -> Dict[str, Any]:
    cutoff = _utc_now() - timedelta(hours=hours)

    total_issues = db.execute(select(func.count(ErrorIssue.id))).scalar() or 0
    status_rows = db.execute(
        select(ErrorIssue.status, func.count(ErrorIssue.id)).group_by(ErrorIssue.status)
    ).all()
    status_breakdown = {s: 0 for s in ERROR_ISSUE_STATUSES}
    for st, cnt in status_rows:
        if st in status_breakdown:
            status_breakdown[st] = int(cnt)

    severity_rows = db.execute(
        select(ErrorIssue.severity, func.count(ErrorIssue.id)).group_by(ErrorIssue.severity)
    ).all()
    severity_breakdown = {sev: 0 for sev in ERROR_SEVERITIES}
    for sev, cnt in severity_rows:
        if sev in severity_breakdown:
            severity_breakdown[sev] = int(cnt)

    critical_open_issues = (
        db.execute(
            select(func.count(ErrorIssue.id)).where(
                ErrorIssue.severity == "critical",
                ErrorIssue.status.in_(("open", "acknowledged", "investigating", "reopened")),
            )
        ).scalar()
        or 0
    )

    occurrences_in_window = (
        db.execute(
            select(func.count(ErrorOccurrence.id)).where(ErrorOccurrence.occurred_at >= cutoff)
        ).scalar()
        or 0
    )

    affected_services_count = (
        db.execute(
            select(func.count(func.distinct(ErrorOccurrence.service))).where(
                ErrorOccurrence.occurred_at >= cutoff
            )
        ).scalar()
        or 0
    )

    top_rows = (
        db.execute(
            select(ErrorIssue)
            .where(ErrorIssue.status.in_(("open", "acknowledged", "investigating", "reopened")))
            .order_by(ErrorIssue.occurrence_count.desc(), ErrorIssue.last_seen_at.desc())
            .limit(10)
        )
        .scalars()
        .all()
    )

    return {
        "window_hours": hours,
        "total_issues": int(total_issues),
        "open_issues": status_breakdown["open"],
        "reopened_issues": status_breakdown["reopened"],
        "resolved_issues": status_breakdown["resolved"],
        "ignored_issues": status_breakdown["ignored"],
        "critical_open_issues": int(critical_open_issues),
        "occurrences_in_window": int(occurrences_in_window),
        "affected_services_count": int(affected_services_count),
        "severity_breakdown": severity_breakdown,
        "status_breakdown": status_breakdown,
        "top_issues": [
            {
                "id": row.id,
                "fingerprint": row.fingerprint,
                "service": row.service,
                "severity": row.severity,
                "status": row.status,
                "error_code": row.error_code,
                "exception_type": row.exception_type,
                "title": redact_secrets(row.title),
                "occurrence_count": row.occurrence_count,
                "first_seen_at": _ensure_utc(row.first_seen_at),
                "last_seen_at": _ensure_utc(row.last_seen_at),
            }
            for row in top_rows
        ],
    }


def get_error_trends(
    db: Session,
    *,
    hours: int = 24,
    bucket: str = "hour",
    service: Optional[str] = None,
    severity: Optional[str] = None,
) -> Dict[str, Any]:
    now = _utc_now()
    cutoff = now - timedelta(hours=hours)

    stmt = select(ErrorOccurrence.occurred_at, ErrorOccurrence.severity).where(
        ErrorOccurrence.occurred_at >= cutoff
    )
    if service:
        stmt = stmt.where(ErrorOccurrence.service == service)
    if severity:
        stmt = stmt.where(ErrorOccurrence.severity == severity)

    rows = db.execute(stmt).all()
    buckets: Dict[datetime, Dict[str, int]] = defaultdict(
        lambda: {"total": 0, "critical": 0, "error": 0, "warning": 0}
    )

    for occurred_at, sev in rows:
        ts = _ensure_utc(occurred_at)
        if ts is None:
            continue
        if bucket == "day":
            key = ts.replace(hour=0, minute=0, second=0, microsecond=0)
        else:
            key = ts.replace(minute=0, second=0, microsecond=0)
        entry = buckets[key]
        entry["total"] += 1
        if sev in ("critical", "error", "warning"):
            entry[sev] += 1

    points = [
        {
            "bucket_start": b_start,
            "total": counts["total"],
            "critical": counts["critical"],
            "error": counts["error"],
            "warning": counts["warning"],
        }
        for b_start, counts in sorted(buckets.items(), key=lambda kv: kv[0])
    ]
    return {
        "window_hours": hours,
        "bucket": bucket,
        "service": service,
        "severity": severity,
        "points": points,
    }


def get_error_services(db: Session, *, hours: int = 24) -> Dict[str, Any]:
    cutoff = _utc_now() - timedelta(hours=hours)

    issue_rows = db.execute(
        select(
            ErrorIssue.service,
            func.count(ErrorIssue.id).label("total_issues"),
            func.sum(
                case(
                    (
                        ErrorIssue.status.in_(("open", "acknowledged", "investigating", "reopened")),
                        1,
                    ),
                    else_=0,
                )
            ).label("open_issues"),
            func.sum(
                case(
                    (
                        (ErrorIssue.severity == "critical")
                        & ErrorIssue.status.in_(
                            ("open", "acknowledged", "investigating", "reopened")
                        ),
                        1,
                    ),
                    else_=0,
                )
            ).label("critical_open_issues"),
            func.max(ErrorIssue.last_seen_at).label("last_error_at"),
        ).group_by(ErrorIssue.service)
    ).all()

    occ_rows = db.execute(
        select(ErrorOccurrence.service, func.count(ErrorOccurrence.id))
        .where(ErrorOccurrence.occurred_at >= cutoff)
        .group_by(ErrorOccurrence.service)
    ).all()
    occ_map = {svc: int(cnt) for svc, cnt in occ_rows}

    services = [
        {
            "service": svc,
            "total_issues": int(total_issues or 0),
            "open_issues": int(open_issues or 0),
            "critical_open_issues": int(critical_open_issues or 0),
            "occurrences_in_window": occ_map.get(svc, 0),
            "last_error_at": _ensure_utc(last_error_at),
        }
        for svc, total_issues, open_issues, critical_open_issues, last_error_at in issue_rows
    ]
    services.sort(
        key=lambda item: (item["critical_open_issues"], item["occurrences_in_window"], item["open_issues"]),
        reverse=True,
    )
    return {"window_hours": hours, "services": services}


def list_error_issues(
    db: Session,
    *,
    status_filter: Optional[str] = None,
    severity_filter: Optional[str] = None,
    service_filter: Optional[str] = None,
    search: Optional[str] = None,
    release: Optional[str] = None,
    sort_by: str = "last_seen_at",
    sort_order: str = "desc",
    skip: int = 0,
    limit: int = 25,
) -> Dict[str, Any]:
    stmt = select(ErrorIssue)
    count_stmt = select(func.count(ErrorIssue.id))

    filters = []
    if status_filter:
        filters.append(ErrorIssue.status == status_filter)
    if severity_filter:
        filters.append(ErrorIssue.severity == severity_filter)
    if service_filter:
        filters.append(ErrorIssue.service == service_filter)
    if release:
        filters.append(ErrorIssue.release == release)
    if search:
        pattern = f"%{search.strip()}%"
        filters.append(
            or_(
                ErrorIssue.title.ilike(pattern),
                ErrorIssue.sanitized_message.ilike(pattern),
                ErrorIssue.exception_type.ilike(pattern),
                ErrorIssue.error_code.ilike(pattern),
                ErrorIssue.source_file.ilike(pattern),
                ErrorIssue.function_name.ilike(pattern),
                ErrorIssue.fingerprint.ilike(pattern),
            )
        )

    for flt in filters:
        stmt = stmt.where(flt)
        count_stmt = count_stmt.where(flt)

    total = db.execute(count_stmt).scalar() or 0

    if sort_by == "severity":
        order_expr = case(
            (ErrorIssue.severity == "critical", 5),
            (ErrorIssue.severity == "error", 4),
            (ErrorIssue.severity == "warning", 3),
            (ErrorIssue.severity == "info", 2),
            else_=1,
        )
    elif sort_by == "occurrence_count":
        order_expr = ErrorIssue.occurrence_count
    elif sort_by == "first_seen_at":
        order_expr = ErrorIssue.first_seen_at
    else:
        order_expr = ErrorIssue.last_seen_at

    if sort_order == "asc":
        stmt = stmt.order_by(order_expr.asc(), ErrorIssue.id.asc())
    else:
        stmt = stmt.order_by(order_expr.desc(), ErrorIssue.id.desc())

    rows = db.execute(stmt.offset(skip).limit(limit)).scalars().all()
    return {
        "total": int(total),
        "skip": skip,
        "limit": limit,
        "items": [serialize_issue_summary(row) for row in rows],
    }


def get_error_issue_detail(db: Session, issue_id: int) -> Optional[Dict[str, Any]]:
    issue = db.execute(select(ErrorIssue).where(ErrorIssue.id == issue_id)).scalar_one_or_none()
    if issue is None:
        return None

    latest_occ = (
        db.execute(
            select(ErrorOccurrence)
            .where(ErrorOccurrence.issue_id == issue_id)
            .order_by(ErrorOccurrence.occurred_at.desc(), ErrorOccurrence.id.desc())
            .limit(1)
        )
        .scalars()
        .first()
    )
    history = (
        db.execute(
            select(ErrorStatusHistory)
            .where(ErrorStatusHistory.issue_id == issue_id)
            .order_by(ErrorStatusHistory.created_at.desc(), ErrorStatusHistory.id.desc())
            .limit(50)
        )
        .scalars()
        .all()
    )

    detail = serialize_issue_summary(issue)
    detail["latest_stack_trace"] = sanitize_stack_trace(issue.latest_stack_trace)
    detail["latest_occurrence"] = serialize_occurrence(latest_occ) if latest_occ else None
    detail["status_history"] = [serialize_status_history(h) for h in history]
    return detail


def list_error_occurrences(
    db: Session,
    *,
    issue_id: int,
    skip: int = 0,
    limit: int = 20,
    request_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    exists = db.execute(select(ErrorIssue.id).where(ErrorIssue.id == issue_id)).scalar_one_or_none()
    if exists is None:
        return None

    stmt = select(ErrorOccurrence).where(ErrorOccurrence.issue_id == issue_id)
    count_stmt = select(func.count(ErrorOccurrence.id)).where(ErrorOccurrence.issue_id == issue_id)
    if request_id:
        stmt = stmt.where(ErrorOccurrence.request_id == request_id)
        count_stmt = count_stmt.where(ErrorOccurrence.request_id == request_id)

    total = db.execute(count_stmt).scalar() or 0
    rows = (
        db.execute(
            stmt.order_by(ErrorOccurrence.occurred_at.desc(), ErrorOccurrence.id.desc())
            .offset(skip)
            .limit(limit)
        )
        .scalars()
        .all()
    )
    return {
        "issue_id": issue_id,
        "total": int(total),
        "skip": skip,
        "limit": limit,
        "items": [serialize_occurrence(row) for row in rows],
    }


def update_error_issue_status(
    db: Session,
    *,
    issue_id: int,
    new_status: str,
    note: Optional[str],
    actor: User,
    ip_address: Optional[str] = None,
    request_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    issue = db.execute(select(ErrorIssue).where(ErrorIssue.id == issue_id)).scalar_one_or_none()
    if issue is None:
        return None

    prev_status = issue.status
    sanitized_note = sanitize_untrusted_text(note, max_length=2000, strip_html=True) if note else None
    now = _utc_now()

    issue.status = new_status
    issue.updated_at = now
    if new_status == "resolved":
        issue.resolved_at = now
    elif new_status in ("open", "reopened", "investigating", "acknowledged"):
        issue.resolved_at = None
    if new_status == "reopened" and prev_status != "reopened":
        issue.reopened_count = (issue.reopened_count or 0) + 1

    history = ErrorStatusHistory(
        issue_id=issue.id,
        from_status=prev_status,
        to_status=new_status,
        changed_by_user_id=actor.id,
        changed_by_email=actor.email,
        note=sanitized_note,
        is_automated=False,
        created_at=now,
    )
    db.add(history)
    db.add(
        AdminAuditLog(
            actor_user_id=actor.id,
            action="error_issue_status_updated",
            resource_type="error_issue",
            resource_id=str(issue.id),
            sanitized_change_summary=(
                f"Changed error issue #{issue.id} ({issue.fingerprint[:12]}) "
                f"from '{prev_status}' to '{new_status}'."
            ),
            ip_address=ip_address,
            request_id=request_id or get_request_id(),
        )
    )
    db.commit()
    return get_error_issue_detail(db, issue.id)


def add_error_issue_note(
    db: Session,
    *,
    issue_id: int,
    note: str,
    actor: User,
    ip_address: Optional[str] = None,
    request_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    issue = db.execute(select(ErrorIssue).where(ErrorIssue.id == issue_id)).scalar_one_or_none()
    if issue is None:
        return None

    sanitized_note = sanitize_untrusted_text(note, max_length=2000, strip_html=True)
    now = _utc_now()
    history = ErrorStatusHistory(
        issue_id=issue.id,
        from_status=issue.status,
        to_status=issue.status,
        changed_by_user_id=actor.id,
        changed_by_email=actor.email,
        note=sanitized_note,
        is_automated=False,
        created_at=now,
    )
    db.add(history)
    db.add(
        AdminAuditLog(
            actor_user_id=actor.id,
            action="error_issue_note_added",
            resource_type="error_issue",
            resource_id=str(issue.id),
            sanitized_change_summary=(
                f"Added diagnostic note to error issue #{issue.id} ({issue.fingerprint[:12]})."
            ),
            ip_address=ip_address,
            request_id=request_id or get_request_id(),
        )
    )
    db.commit()
    db.refresh(history)
    return serialize_status_history(history)


def export_error_diagnostics(
    db: Session,
    *,
    export_format: str = "json",
    status_filter: Optional[str] = None,
    severity_filter: Optional[str] = None,
    service_filter: Optional[str] = None,
    issue_id: Optional[int] = None,
    limit: int = 50,
) -> Tuple[str, str, str]:
    """
    Generate sanitized diagnostic export in JSON or Markdown format.
    Excludes private user emails/PII and re-applies secret redaction as defense-in-depth.
    Returns `(content_str, media_type, filename)`.
    """
    stmt = select(ErrorIssue)
    if issue_id is not None:
        stmt = stmt.where(ErrorIssue.id == issue_id)
    if status_filter:
        stmt = stmt.where(ErrorIssue.status == status_filter)
    if severity_filter:
        stmt = stmt.where(ErrorIssue.severity == severity_filter)
    if service_filter:
        stmt = stmt.where(ErrorIssue.service == service_filter)

    issues = (
        db.execute(
            stmt.order_by(ErrorIssue.last_seen_at.desc(), ErrorIssue.id.desc()).limit(limit)
        )
        .scalars()
        .all()
    )

    exported_issues: List[Dict[str, Any]] = []
    for issue in issues:
        recent_occs = (
            db.execute(
                select(ErrorOccurrence)
                .where(ErrorOccurrence.issue_id == issue.id)
                .order_by(ErrorOccurrence.occurred_at.desc(), ErrorOccurrence.id.desc())
                .limit(5)
            )
            .scalars()
            .all()
        )
        exported_issues.append(
            {
                "id": issue.id,
                "fingerprint": issue.fingerprint,
                "service": issue.service,
                "severity": issue.severity,
                "status": issue.status,
                "error_code": issue.error_code,
                "exception_type": issue.exception_type,
                "title": redact_secrets(issue.title),
                "sanitized_message": redact_secrets(issue.sanitized_message),
                "source_location": {
                    "source_file": issue.source_file,
                    "function_name": issue.function_name,
                    "line_number": issue.line_number,
                },
                "release": issue.release,
                "environment": issue.environment,
                "occurrence_count": issue.occurrence_count,
                "reopened_count": issue.reopened_count,
                "first_seen_at": _ensure_utc(issue.first_seen_at).isoformat(),
                "last_seen_at": _ensure_utc(issue.last_seen_at).isoformat(),
                "last_request_id": issue.last_request_id,
                "latest_stack_trace": sanitize_stack_trace(issue.latest_stack_trace),
                "recent_occurrences": [
                    {
                        "id": occ.id,
                        "request_id": occ.request_id,
                        "http_method": occ.http_method,
                        "http_path": occ.http_path,
                        "http_status": occ.http_status,
                        "occurred_at": _ensure_utc(occ.occurred_at).isoformat(),
                        "sanitized_message": redact_secrets(occ.sanitized_message),
                        "context": _parse_context_json(occ.context_json),
                    }
                    for occ in recent_occs
                ],
            }
        )

    export_doc = {
        "generated_at": _utc_now().isoformat(),
        "release": settings.effective_release,
        "environment": settings.ENVIRONMENT,
        "redaction_applied": True,
        "issue_count": len(exported_issues),
        "issues": exported_issues,
    }

    if export_format == "markdown":
        lines = [
            "# Parallax Diagnostic Error Export",
            "",
            f"- **Generated At:** `{export_doc['generated_at']}`",
            f"- **Release:** `{export_doc['release']}`",
            f"- **Environment:** `{export_doc['environment']}`",
            f"- **Issues Exported:** `{export_doc['issue_count']}`",
            "- **Sanitization:** Secrets redacted; private user PII excluded.",
            "",
        ]
        for item in exported_issues:
            loc = item["source_location"]
            loc_str = f"{loc['source_file'] or 'unknown'}:{loc['line_number'] or '?'} ({loc['function_name'] or 'unknown'})"
            lines.extend(
                [
                    f"## Issue #{item['id']} — [{item['severity'].upper()}] {item['title']}",
                    "",
                    f"- **Fingerprint:** `{item['fingerprint']}`",
                    f"- **Service:** `{item['service']}` | **Status:** `{item['status']}`",
                    f"- **Exception:** `{item['exception_type']}` | **Error Code:** `{item['error_code'] or 'N/A'}`",
                    f"- **Location:** `{loc_str}`",
                    f"- **Occurrences:** `{item['occurrence_count']}` (Reopened: `{item['reopened_count']}`)",
                    f"- **First Seen:** `{item['first_seen_at']}` | **Last Seen:** `{item['last_seen_at']}`",
                    f"- **Last Request ID:** `{item['last_request_id'] or 'N/A'}`",
                    "",
                    "**Sanitized Message:**",
                    "```text",
                    item["sanitized_message"],
                    "```",
                ]
            )
            if item["latest_stack_trace"]:
                lines.extend(
                    [
                        "**Latest Stack Trace (Sanitized):**",
                        "```text",
                        item["latest_stack_trace"],
                        "```",
                    ]
                )
            lines.append("")
        md_content = redact_secrets("\n".join(lines))
        return md_content, "text/markdown; charset=utf-8", "parallax-errors-export.md"

    json_content = redact_secrets(json.dumps(export_doc, indent=2, ensure_ascii=False))
    return json_content, "application/json", "parallax-errors-export.json"


def get_error_monitoring_health(db: Session) -> Dict[str, Any]:
    """Unified health across DB, Qdrant, RSS scheduler, error pipeline, active error counts, and alerts."""
    from sqlalchemy import text
    from app.services.scheduler import get_rss_scheduler
    from app.services.vector_db import get_vector_db_service

    now = _utc_now()

    # 1. PostgreSQL / DB health
    db_ok = False
    db_detail = "ok"
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:
        db_detail = f"unavailable: {type(exc).__name__}"

    # 2. Qdrant vector DB health
    qdrant_ok = False
    qdrant_detail = "ok"
    try:
        vdb = get_vector_db_service()
        qdrant_ok = vdb is not None and getattr(vdb, "_client", None) is not None
        if not qdrant_ok:
            qdrant_detail = "client_uninitialized"
    except Exception as exc:
        qdrant_detail = f"unavailable: {type(exc).__name__}"

    # 3. RSS Scheduler health
    scheduler_info: Dict[str, Any] = {
        "healthy": False,
        "enabled": bool(settings.RSS_SCHEDULER_ENABLED),
        "is_running": False,
        "last_run_status": None,
        "last_run_time": None,
    }
    try:
        sched_status = get_rss_scheduler().get_status()
        sched_running = bool(sched_status.get("is_running", False))
        sched_last_status = sched_status.get("last_run_status")
        scheduler_info = {
            "healthy": (not settings.RSS_SCHEDULER_ENABLED)
            or (sched_running and sched_last_status != "failed"),
            "enabled": bool(sched_status.get("enabled", settings.RSS_SCHEDULER_ENABLED)),
            "is_running": sched_running,
            "last_run_status": sched_last_status,
            "last_run_time": sched_status.get("last_run_time"),
        }
    except Exception as exc:
        scheduler_info["detail"] = f"error: {type(exc).__name__}"

    # 4. Error pipeline stats
    pipeline_stats = _error_pipeline.stats()

    # 5. Live error counts
    critical_open = 0
    open_issues = 0
    occ_last_hour = 0
    if db_ok:
        hour_ago = now - timedelta(hours=1)
        critical_open = (
            db.execute(
                select(func.count(ErrorIssue.id)).where(
                    ErrorIssue.severity == "critical",
                    ErrorIssue.status.in_(("open", "acknowledged", "investigating", "reopened")),
                )
            ).scalar()
            or 0
        )
        open_issues = (
            db.execute(
                select(func.count(ErrorIssue.id)).where(
                    ErrorIssue.status.in_(("open", "acknowledged", "investigating", "reopened"))
                )
            ).scalar()
            or 0
        )
        occ_last_hour = (
            db.execute(
                select(func.count(ErrorOccurrence.id)).where(
                    ErrorOccurrence.occurred_at >= hour_ago
                )
            ).scalar()
            or 0
        )

    if not db_ok:
        overall_status = "unhealthy"
    elif not qdrant_ok or not pipeline_stats["healthy"] or critical_open > 0:
        overall_status = "degraded"
    else:
        overall_status = "healthy"

    return {
        "status": overall_status,
        "checked_at": now,
        "release": settings.effective_release,
        "environment": settings.ENVIRONMENT,
        "components": {
            "database": {"healthy": db_ok, "detail": db_detail},
            "qdrant": {"healthy": qdrant_ok, "detail": qdrant_detail},
            "scheduler": scheduler_info,
            "error_pipeline": pipeline_stats,
        },
        "error_counts": {
            "critical_open_issues": int(critical_open),
            "open_issues": int(open_issues),
            "occurrences_last_hour": int(occ_last_hour),
        },
        "alerts": error_alert_manager.snapshot(),
    }
