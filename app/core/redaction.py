"""
Centralized Secret Redaction and Untrusted Diagnostic Sanitization.

Prevents credentials, JWTs, API keys, cookies, database passwords, and executable
HTML/script payloads from entering logs, error monitoring tables, or exports.
"""

from __future__ import annotations

import re
from typing import Any, Mapping

REDACTED = "[REDACTED]"

# Precompiled secret detection patterns
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_BEARER_RE = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_ENC_V1_RE = re.compile(r"\benc:v1:[A-Za-z0-9+/=_-]+")
_API_KEY_RE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{12,}|AIza[A-Za-z0-9_-]{20,}|GOCSPX-[A-Za-z0-9_-]{12,}|AKIA[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{20,})\b"
)
_URI_CRED_RE = re.compile(
    r"(?i)\b(postgres(?:ql)?(?:\+\w+)?|mysql(?:\+\w+)?|redis|rediss|amqp|amqps|mongodb(?:\+srv)?|smtp|smtps)://([^:/\s@]+):([^@\s]+)@"
)
_KV_SECRET_RE = re.compile(
    r"(?i)\b(password|passwd|pwd|secret|jwt_secret_key|token|api[_-]?key|access[_-]?token|refresh[_-]?token|authorization|cookie|set-cookie|client[_-]?secret|mfa[_-]?secret|pending_mfa_secret|smtp_password|qdrant_api_key|private[_-]?key)\b(\s*[:=]\s*)(?!\[REDACTED)(['\"]?)([^\s'\",;&}\]]+)\3"
)
_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:token|access_token|refresh_token|api_key|apikey|key|secret|password|pwd|code|sig)=)([^&\s#]+)"
)

# Untrusted HTML / dangerous URL scheme scrubbers
_SCRIPT_STYLE_RE = re.compile(r"(?is)<(script|style|iframe|object|embed)[^>]*>.*?</\1>")
_HTML_TAG_RE = re.compile(r"(?s)<[^>]+>")
_DANGEROUS_SCHEME_RE = re.compile(r"(?i)\b(?:javascript|vbscript|data\s*:\s*text/html)\s*:")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

SENSITIVE_KEY_SUBSTRINGS = (
    "password",
    "passwd",
    "pwd",
    "secret",
    "token",
    "authorization",
    "cookie",
    "api_key",
    "apikey",
    "jwt",
    "credential",
    "private_key",
    "otp",
    "totp",
    "passphrase",
    "database_url",
    "connection_string",
    "session_id",
)


def is_sensitive_key(key: str) -> bool:
    normalized = str(key).strip().lower().replace("-", "_")
    return any(marker in normalized for marker in SENSITIVE_KEY_SUBSTRINGS)


def redact_secrets(text: str) -> str:
    """Redact credentials, JWTs, API keys, and sensitive key/value pairs from a string."""
    if not text:
        return ""
    cleaned = _CONTROL_CHARS_RE.sub("", text)
    cleaned = _JWT_RE.sub("[REDACTED_JWT]", cleaned)
    cleaned = _ENC_V1_RE.sub("[REDACTED_SECRET]", cleaned)
    cleaned = _API_KEY_RE.sub("[REDACTED_API_KEY]", cleaned)
    cleaned = _URI_CRED_RE.sub(r"\1://\2:[REDACTED]@", cleaned)
    cleaned = _BEARER_RE.sub(r"\1 [REDACTED]", cleaned)
    cleaned = _KV_SECRET_RE.sub(r"\1\2[REDACTED]", cleaned)
    cleaned = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", cleaned)
    return cleaned


def sanitize_untrusted_text(
    text: str | None,
    *,
    max_length: int = 1000,
    strip_html: bool = True,
) -> str:
    """
    Sanitize untrusted text (e.g., frontend telemetry, external RSS messages, user notes):
    strips control chars, removes executable HTML/script payloads, neutralizes unsafe
    URI schemes, redacts secrets, and enforces length caps.
    """
    if text is None:
        return ""
    cleaned = str(text)
    cleaned = _CONTROL_CHARS_RE.sub("", cleaned)
    if strip_html:
        cleaned = _SCRIPT_STYLE_RE.sub(" ", cleaned)
        cleaned = _HTML_TAG_RE.sub("", cleaned)
        cleaned = _DANGEROUS_SCHEME_RE.sub("blocked-scheme:", cleaned)
    cleaned = redact_secrets(cleaned)
    cleaned = cleaned.strip()
    if max_length > 0 and len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 3] + "..."
    return cleaned


def sanitize_stack_trace(stack_trace: str | None, *, max_length: int = 8000) -> str | None:
    """Redact secrets and remove dangerous HTML/control bytes from stack traces while preserving lines."""
    if not stack_trace:
        return None
    cleaned = _CONTROL_CHARS_RE.sub("", str(stack_trace))
    cleaned = _SCRIPT_STYLE_RE.sub(" ", cleaned)
    cleaned = _DANGEROUS_SCHEME_RE.sub("blocked-scheme:", cleaned)
    cleaned = redact_secrets(cleaned)
    if len(cleaned) > max_length:
        cleaned = cleaned[: max_length - 16] + "\n...[truncated]"
    return cleaned


def redact_value(
    value: Any,
    *,
    max_depth: int = 4,
    max_items: int = 20,
    max_str_length: int = 500,
    strip_html: bool = True,
) -> Any:
    """Recursively sanitize and redact arbitrary JSON-like structures."""
    if max_depth <= 0:
        return "[TRUNCATED]"

    if value is None or isinstance(value, (bool, int, float)):
        return value

    if isinstance(value, str):
        return sanitize_untrusted_text(value, max_length=max_str_length, strip_html=strip_html)

    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for idx, (k, v) in enumerate(value.items()):
            if idx >= max_items:
                result["_truncated_keys"] = len(value) - max_items
                break
            key_str = sanitize_untrusted_text(str(k), max_length=80, strip_html=True)
            if is_sensitive_key(key_str):
                result[key_str] = REDACTED
            else:
                result[key_str] = redact_value(
                    v,
                    max_depth=max_depth - 1,
                    max_items=max_items,
                    max_str_length=max_str_length,
                    strip_html=strip_html,
                )
        return result

    if isinstance(value, (list, tuple, set)):
        seq = list(value)
        sanitized_list = [
            redact_value(
                item,
                max_depth=max_depth - 1,
                max_items=max_items,
                max_str_length=max_str_length,
                strip_html=strip_html,
            )
            for item in seq[:max_items]
        ]
        if len(seq) > max_items:
            sanitized_list.append(f"...[{len(seq) - max_items} more items]")
        return sanitized_list

    return sanitize_untrusted_text(repr(value), max_length=max_str_length, strip_html=strip_html)
