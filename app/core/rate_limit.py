"""
In-Process Sliding-Window Rate Limiter, Login Brute-Force Protection, and AI Cost Quota Guard.

Thread-safe, zero external paid dependencies, configurable via environment variables.
Returns HTTP 429 Too Many Requests with Retry-After headers when limits are exceeded.
"""

from collections import defaultdict, deque
from datetime import datetime, timezone
import threading
import time
from typing import Deque, Dict, Optional, Tuple

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.admin import AIUsageLog


class RateLimiterStore:
    """Thread-safe sliding window rate limiter & login failure tracker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: Dict[str, Deque[float]] = defaultdict(deque)
        self._failed_logins: Dict[str, Deque[float]] = defaultdict(deque)
        self._lockouts: Dict[str, float] = {}

    def reset(self) -> None:
        """Clear all counters (useful for isolated automated tests)."""
        with self._lock:
            self._buckets.clear()
            self._failed_logins.clear()
            self._lockouts.clear()

    def check_rate_limit(self, key: str, limit: int, window_seconds: int = 60) -> Tuple[bool, int]:
        """
        Check and record one request against `key`.
        Returns (allowed, retry_after_seconds).
        """
        if not settings.RATE_LIMIT_ENABLED or limit <= 0:
            return True, 0

        now = time.monotonic()
        cutoff = now - window_seconds

        with self._lock:
            dq = self._buckets[key]
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= limit:
                retry_after = max(1, int(window_seconds - (now - dq[0])) + 1)
                return False, retry_after
            dq.append(now)
            return True, 0

    def is_login_locked(self, key: str) -> Tuple[bool, int]:
        """Check whether `(ip, email)` is temporarily locked out due to repeated failed logins."""
        if not settings.RATE_LIMIT_ENABLED:
            return False, 0

        now = time.monotonic()
        with self._lock:
            until = self._lockouts.get(key)
            if until is None:
                return False, 0
            if now >= until:
                del self._lockouts[key]
                self._failed_logins.pop(key, None)
                return False, 0
            return True, max(1, int(until - now) + 1)

    def record_login_failure(self, key: str) -> None:
        """Record a failed login attempt and engage lockout if threshold exceeded."""
        if not settings.RATE_LIMIT_ENABLED:
            return
        now = time.monotonic()
        window = settings.LOGIN_FAIL_LOCKOUT_SECONDS
        with self._lock:
            dq = self._failed_logins[key]
            while dq and dq[0] <= now - window:
                dq.popleft()
            dq.append(now)
            if len(dq) >= settings.LOGIN_FAIL_LOCKOUT_THRESHOLD:
                self._lockouts[key] = now + window

    def clear_login_failures(self, key: str) -> None:
        """Reset failure tracking on successful login."""
        with self._lock:
            self._failed_logins.pop(key, None)
            self._lockouts.pop(key, None)


rate_limiter = RateLimiterStore()

# Path prefixes classified by rate-limit tier
_AUTH_RATE_PATHS = (
    "/auth/login",
    "/auth/register",
    "/auth/forgot-password",
    "/auth/reset-password",
    "/auth/google",
    "/auth/mfa/verify",
)

_AI_RATE_MARKERS = (
    "/embeddings/generate",
    "/tone-framing/analyze",
    "/political-signals/analyze",
    "/ai-detection/analyze",
    "/extract",
    "/reports/generate",
    "/match",
    "/detect-duplicates",
    "/comparisons",
    "/stories/group",
)

_AI_LAZY_GET_MARKERS = (
    "/extraction",
    "/topics",
    "/entities",
    "/facts",
    "/quotes",
    "/tone-framing",
    "/tone",
    "/political-signals",
    "/political-entities",
    "/political-evidence",
    "/ai-detection",
)


def _client_identifier(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


async def rate_limit_middleware(request: Request, call_next):
    """HTTP middleware enforcing configurable rate limits with 429 + Retry-After."""
    if not settings.RATE_LIMIT_ENABLED:
        return await call_next(request)

    path = request.url.path
    if path in ("/health", "/health/live", "/health/ready", "/"):
        return await call_next(request)

    client_ip = _client_identifier(request)

    if "/telemetry/frontend-errors" in path and request.method == "POST":
        allowed, retry_after = rate_limiter.check_rate_limit(
            f"telemetry:{client_ip}",
            limit=settings.TELEMETRY_RATE_LIMIT_PER_MINUTE,
            window_seconds=60,
        )
        if not allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Too many telemetry submissions. Please slow down."},
                headers={"Retry-After": str(retry_after)},
            )
    elif any(marker in path for marker in _AUTH_RATE_PATHS) and request.method == "POST":
        allowed, retry_after = rate_limiter.check_rate_limit(
            f"auth:{client_ip}:{path}",
            limit=settings.AUTH_RATE_LIMIT_PER_MINUTE,
            window_seconds=60,
        )
        if not allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Too many authentication requests. Please wait before retrying."},
                headers={"Retry-After": str(retry_after)},
            )
    elif any(marker in path for marker in _AI_RATE_MARKERS) and request.method == "POST":
        allowed, retry_after = rate_limiter.check_rate_limit(
            f"ai:{client_ip}",
            limit=settings.AI_RATE_LIMIT_PER_MINUTE,
            window_seconds=60,
        )
        if not allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Analysis rate limit exceeded. Please retry shortly."},
                headers={"Retry-After": str(retry_after)},
            )
    elif any(marker in path for marker in _AI_LAZY_GET_MARKERS) and request.method == "GET":
        allowed, retry_after = rate_limiter.check_rate_limit(
            f"ai_get:{client_ip}",
            limit=settings.API_RATE_LIMIT_PER_MINUTE,
            window_seconds=60,
        )
        if not allowed:
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": "Too many analysis requests. Please retry shortly."},
                headers={"Retry-After": str(retry_after)},
            )

    return await call_next(request)


def check_and_log_ai_usage(
    db: Session,
    operation_type: str,
    provider: str = "local",
    model: str = "heuristic-v1",
    user_id: Optional[int] = None,
    input_tokens: int = 0,
    output_tokens: int = 0,
    estimated_cost: float = 0.0,
) -> AIUsageLog:
    """
    Enforce per-user and global daily AI usage quotas and record usage to `ai_usage_logs`.
    Raises HTTP 429 if either quota is exceeded.
    """
    day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    global_count = (
        db.execute(
            select(func.count(AIUsageLog.id)).where(AIUsageLog.created_at >= day_start)
        ).scalar()
        or 0
    )
    if global_count >= settings.AI_DAILY_GLOBAL_QUOTA:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Global daily AI processing quota reached. Please try again tomorrow.",
        )

    if user_id is not None:
        user_count = (
            db.execute(
                select(func.count(AIUsageLog.id)).where(
                    AIUsageLog.user_id == user_id,
                    AIUsageLog.created_at >= day_start,
                )
            ).scalar()
            or 0
        )
        if user_count >= settings.AI_DAILY_USER_QUOTA:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Your daily AI analysis quota has been reached.",
            )

    log = AIUsageLog(
        user_id=user_id,
        operation_type=operation_type,
        provider=provider,
        model=model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost=estimated_cost,
        request_status="success",
    )
    db.add(log)
    db.flush()
    return log
