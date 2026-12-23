"""
Security Headers, Request ID Propagation, Structured Access Logging, and Lightweight Metrics.

Never logs passwords, Authorization headers, cookies, or raw tokens.
"""

from collections import deque
import logging
import threading
import time
from typing import Deque, Dict

from fastapi import Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import settings
from app.core.tracing import ensure_request_id, reset_request_id, set_request_id

logger = logging.getLogger("parallax.http")


class RuntimeMetrics:
    """Thread-safe in-memory observability metrics for admin diagnostics."""

    def __init__(self, max_latencies: int = 500) -> None:
        self._lock = threading.Lock()
        self.total_requests: int = 0
        self.error_4xx: int = 0
        self.error_5xx: int = 0
        self.auth_failures: int = 0
        self._latencies_ms: Deque[float] = deque(maxlen=max_latencies)
        self.started_at: float = time.time()

    def record(self, status_code: int, latency_ms: float, path: str) -> None:
        with self._lock:
            self.total_requests += 1
            if 400 <= status_code < 500:
                self.error_4xx += 1
            elif status_code >= 500:
                self.error_5xx += 1
            if status_code in (401, 403) and "/auth/" in path:
                self.auth_failures += 1
            self._latencies_ms.append(latency_ms)

    def snapshot(self) -> Dict[str, float | int]:
        with self._lock:
            lats = sorted(self._latencies_ms)
            n = len(lats)
            p50 = lats[int(n * 0.50)] if n else 0.0
            p95 = lats[min(n - 1, int(n * 0.95))] if n else 0.0
            p99 = lats[min(n - 1, int(n * 0.99))] if n else 0.0
            return {
                "uptime_seconds": round(time.time() - self.started_at, 1),
                "total_requests": self.total_requests,
                "error_4xx": self.error_4xx,
                "error_5xx": self.error_5xx,
                "auth_failures": self.auth_failures,
                "p50_latency_ms": round(p50, 2),
                "p95_latency_ms": round(p95, 2),
                "p99_latency_ms": round(p99, 2),
            }


runtime_metrics = RuntimeMetrics()

def _build_csp_header() -> str:
    """Build Content Security Policy compatible with Google GSI without leaking localhost in production."""
    connect_sources = ["'self'", "https://accounts.google.com/gsi/"]
    if not settings.is_production:
        connect_sources.extend(["http://localhost:8000", "http://127.0.0.1:8000"])
    return (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://accounts.google.com/gsi/client; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://accounts.google.com/gsi/style; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: https:; "
        "frame-src 'self' https://accounts.google.com/gsi/; "
        f"connect-src {' '.join(connect_sources)}; "
        "frame-ancestors 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )


async def security_and_observability_middleware(request: Request, call_next):
    """Attach validated X-Request-ID, propagate ContextVar, apply security headers, and record metrics."""
    request_id = ensure_request_id(request.headers.get("x-request-id"))
    request.state.request_id = request_id
    rid_token = set_request_id(request_id)

    start = time.perf_counter()
    try:
        response = await call_next(request)
        elapsed_ms = (time.perf_counter() - start) * 1000.0

        runtime_metrics.record(response.status_code, elapsed_ms, request.url.path)

        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        response.headers["Content-Security-Policy"] = _build_csp_header()

        if settings.is_production or request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"

        logger.info(
            "request_id=%s method=%s path=%s status=%d latency_ms=%.2f",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            elapsed_ms,
        )
        return response
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        runtime_metrics.record(500, elapsed_ms, request.url.path)
        svc = "database" if isinstance(exc, SQLAlchemyError) else "api"
        try:
            from app.services.error_monitoring import capture_exception

            capture_exception(
                exc,
                service=svc,
                severity="critical",
                error_code="DATABASE_ERROR" if svc == "database" else "UNHANDLED_SERVER_ERROR",
                request_id=request_id,
                http_method=request.method,
                http_path=request.url.path,
                http_status=500,
            )
        except Exception:
            pass
        logger.exception("Unhandled server exception request_id=%s service=%s", request_id, svc)
        error_response = JSONResponse(
            status_code=500,
            content={
                "detail": "An internal server error occurred.",
                "request_id": request_id,
            },
        )
        error_response.headers["X-Request-ID"] = request_id
        error_response.headers["X-Content-Type-Options"] = "nosniff"
        error_response.headers["X-Frame-Options"] = "DENY"
        error_response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        error_response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
        error_response.headers["Content-Security-Policy"] = _build_csp_header()
        if settings.is_production or request.url.scheme == "https":
            error_response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return error_response
    finally:
        reset_request_id(rid_token)
