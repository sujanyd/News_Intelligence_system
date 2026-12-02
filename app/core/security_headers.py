"""
Security Headers, Request ID Propagation, Structured Access Logging, and Lightweight Metrics.

Never logs passwords, Authorization headers, cookies, or raw tokens.
"""

from collections import deque
import logging
import threading
import time
import uuid
from typing import Deque, Dict

from fastapi import Request

from app.core.config import settings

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
    """Attach X-Request-ID, apply security headers, and record sanitized structured metrics."""
    request_id = request.headers.get("x-request-id") or str(uuid.uuid4())
    request.state.request_id = request_id

    start = time.perf_counter()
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
