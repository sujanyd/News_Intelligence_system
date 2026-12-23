"""
Request Correlation Context and Structured JSON Logging.

Propagates request_id, service name, and optional user_id across FastAPI handlers,
synchronous services, and background tasks via Python ContextVars.
"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar, Token
from datetime import datetime, timezone
import json
import logging
import re
from typing import Any, Iterator, Optional
import uuid

from app.core.config import settings
from app.core.redaction import redact_secrets

REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_request_id_var: ContextVar[Optional[str]] = ContextVar("parallax_request_id", default=None)
_service_var: ContextVar[Optional[str]] = ContextVar("parallax_service", default=None)
_user_id_var: ContextVar[Optional[int]] = ContextVar("parallax_user_id", default=None)


def sanitize_request_id(candidate: Optional[str]) -> Optional[str]:
    """Return candidate if it matches the safe correlation ID pattern, else None."""
    if not candidate:
        return None
    trimmed = str(candidate).strip()
    if REQUEST_ID_PATTERN.match(trimmed):
        return trimmed
    return None


def ensure_request_id(candidate: Optional[str] = None) -> str:
    """Validate an incoming request ID or mint a new UUID4 correlation ID."""
    valid = sanitize_request_id(candidate)
    if valid:
        return valid
    return str(uuid.uuid4())


def get_request_id() -> Optional[str]:
    return _request_id_var.get()


def set_request_id(request_id: Optional[str]) -> Token[Optional[str]]:
    return _request_id_var.set(sanitize_request_id(request_id))


def reset_request_id(token: Token[Optional[str]]) -> None:
    _request_id_var.reset(token)


def get_current_service() -> Optional[str]:
    return _service_var.get()


def get_current_trace_user_id() -> Optional[int]:
    return _user_id_var.get()


def get_trace_context() -> dict[str, Any]:
    return {
        "request_id": _request_id_var.get(),
        "service": _service_var.get(),
        "user_id": _user_id_var.get(),
    }


@contextmanager
def trace_context(
    *,
    request_id: Optional[str] = None,
    service: Optional[str] = None,
    user_id: Optional[int] = None,
) -> Iterator[str]:
    """
    Bind correlation context for a request or background job (e.g., RSS scheduler run).
    Preserves existing request_id if not overridden; generates one if absent.
    """
    effective_rid = sanitize_request_id(request_id) or _request_id_var.get() or str(uuid.uuid4())
    rid_tok = _request_id_var.set(effective_rid)
    svc_tok = _service_var.set(service if service is not None else _service_var.get())
    uid_tok = _user_id_var.set(user_id if user_id is not None else _user_id_var.get())
    try:
        yield effective_rid
    finally:
        _request_id_var.reset(rid_tok)
        _service_var.reset(svc_tok)
        _user_id_var.reset(uid_tok)


class StructuredJSONFormatter(logging.Formatter):
    """Formats log records into redacted single-line JSON with correlation context."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_secrets(record.getMessage()),
            "request_id": getattr(record, "request_id", None) or get_request_id(),
            "service": getattr(record, "service", None) or get_current_service() or "api",
            "release": settings.effective_release,
            "environment": settings.ENVIRONMENT,
            "source_file": record.pathname,
            "function_name": record.funcName,
            "line_number": record.lineno,
        }
        if record.exc_info and record.exc_info[0] is not None:
            payload["exception_type"] = record.exc_info[0].__name__
            payload["stack_trace"] = redact_secrets(self.formatException(record.exc_info))
        return json.dumps(payload, ensure_ascii=False, default=str)


_STRUCTURED_LOGGING_CONFIGURED = False


def configure_structured_logging(level: int = logging.INFO) -> None:
    """Attach structured JSON formatting to Parallax application loggers without duplicating handlers."""
    global _STRUCTURED_LOGGING_CONFIGURED
    if _STRUCTURED_LOGGING_CONFIGURED:
        return
    parallax_logger = logging.getLogger("parallax")
    if not parallax_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(StructuredJSONFormatter())
        parallax_logger.addHandler(handler)
    parallax_logger.setLevel(level)
    _STRUCTURED_LOGGING_CONFIGURED = True
