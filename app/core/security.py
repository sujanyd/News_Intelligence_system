"""
Core Security Utilities.

Handles:
- Password hashing and verification using Argon2id
- JWT token encoding and decoding
- Cryptographic token generation and SHA-256 hashing for sessions and single-use tokens
"""

import hashlib
import secrets
from datetime import datetime, timezone, timedelta
from typing import Any, Optional
import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError

from app.core.config import settings

# Argon2id password hasher instance
# Default parameters provide robust OWASP-recommended protection
_ph = PasswordHasher()


def hash_password(password: str) -> str:
    """
    Hash a plain password using Argon2id.
    """
    return _ph.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    Verify a plain password against an Argon2id hash.
    Safely handles invalid hashes and verification errors.
    """
    try:
        return _ph.verify(hashed_password, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(hashed_password: str) -> bool:
    """
    Check if the password hash needs to be re-hashed with updated parameters.
    """
    try:
        return _ph.check_needs_rehash(hashed_password)
    except Exception:
        return True


def hash_token(raw_token: str) -> str:
    """
    Compute a SHA-256 hash of a raw token string (refresh token, reset token, etc.)
    Raw tokens are never stored plaintext in the database.
    """
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_secure_token(nbytes: int = 32) -> str:
    """
    Generate a cryptographically secure URL-safe random string.
    """
    return secrets.token_urlsafe(nbytes)


def create_access_token(
    subject: str,
    role: str,
    expires_delta: Optional[timedelta] = None,
    extra_claims: Optional[dict[str, Any]] = None,
) -> str:
    """
    Generate an encoded JWT access token with user ID (sub), role, and expiration.
    """
    now = datetime.now(timezone.utc)
    if expires_delta:
        expire = now + expires_delta
    else:
        expire = now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)

    payload: dict[str, Any] = {
        "sub": str(subject),
        "role": str(role),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "access",
    }
    if extra_claims:
        payload.update(extra_claims)

    encoded_jwt = jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )
    return encoded_jwt


def decode_access_token(token: str) -> Optional[dict[str, Any]]:
    """
    Decode and validate a JWT access token.
    Returns the decoded claims dictionary, or None if token is invalid or expired.
    """
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"verify_exp": True},
        )
        if payload.get("type") != "access":
            return None
        return payload
    except (jwt.PyJWTError, Exception):
        return None
