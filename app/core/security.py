"""
Core Security Utilities.

Handles:
- Password hashing and verification using Argon2id
- JWT access & MFA challenge token encoding and decoding
- Cryptographic token generation and SHA-256 hashing for sessions and single-use tokens
- RFC 6238 TOTP Multi-Factor Authentication (pure stdlib, zero paid services)
- Cryptographic Google ID Token verification against Google's JWKS public keys
"""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import datetime, timezone, timedelta
from typing import Any, Optional
from urllib.parse import quote

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError, VerificationError, InvalidHashError

from app.core.config import settings

# Argon2id password hasher instance (OWASP-recommended defaults)
_ph = PasswordHasher()

GOOGLE_JWKS_URL = "https://www.googleapis.com/oauth2/v3/certs"
GOOGLE_ISSUERS = ("accounts.google.com", "https://accounts.google.com")
_google_jwk_client: Optional[jwt.PyJWKClient] = None


def hash_password(password: str) -> str:
    """Hash a plain password using Argon2id."""
    return _ph.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain password against an Argon2id hash."""
    try:
        return _ph.verify(hashed_password, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(hashed_password: str) -> bool:
    """Check if the password hash needs to be re-hashed with updated parameters."""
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
    """Generate a cryptographically secure URL-safe random string."""
    return secrets.token_urlsafe(nbytes)


def create_access_token(
    subject: str,
    role: str,
    expires_delta: Optional[timedelta] = None,
    extra_claims: Optional[dict[str, Any]] = None,
) -> str:
    """Generate an encoded JWT access token with user ID (sub), role, and expiration."""
    now = datetime.now(timezone.utc)
    expire = now + (
        expires_delta
        if expires_delta
        else timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )

    payload: dict[str, Any] = {
        "sub": str(subject),
        "role": str(role),
        "iat": int(now.timestamp()),
        "exp": int(expire.timestamp()),
        "type": "access",
    }
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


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


def create_mfa_challenge_token(user_id: int, provider: str = "local") -> str:
    """Generate a short-lived (5 minute) MFA challenge token."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "type": "mfa_challenge",
        "provider": provider,
        "jti": secrets.token_urlsafe(16),
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=5)).timestamp()),
    }
    return jwt.encode(
        payload,
        settings.JWT_SECRET_KEY,
        algorithm=settings.JWT_ALGORITHM,
    )


def decode_mfa_challenge_token(token: str) -> Optional[dict[str, Any]]:
    """Decode and validate a short-lived MFA challenge token."""
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
            options={"verify_exp": True},
        )
        if payload.get("type") != "mfa_challenge":
            return None
        return payload
    except (jwt.PyJWTError, Exception):
        return None


# ==============================================================================
# RFC 6238 TOTP Multi-Factor Authentication (stdlib HMAC-SHA1)
# ==============================================================================

_MFA_ENC_PREFIX = "enc:v1:"


def _derive_mfa_keys() -> tuple[bytes, bytes]:
    """Derive independent 256-bit encryption and MAC keys from JWT_SECRET_KEY."""
    secret_bytes = settings.JWT_SECRET_KEY.encode("utf-8")
    enc_key = hmac.new(secret_bytes, b"parallax-mfa-enc-v1", hashlib.sha256).digest()
    mac_key = hmac.new(secret_bytes, b"parallax-mfa-mac-v1", hashlib.sha256).digest()
    return enc_key, mac_key


def _mfa_keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    """Generate a deterministic HMAC-SHA256 counter-mode keystream."""
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(enc_key, nonce + struct.pack(">I", counter), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def encrypt_mfa_secret(plain_secret: str) -> str:
    """
    Encrypt a Base32 TOTP secret at rest using stdlib Encrypt-then-MAC
    (128-bit random nonce + HMAC-SHA256 CTR stream + HMAC-SHA256 authentication tag).
    """
    if not plain_secret:
        raise ValueError("MFA secret cannot be empty.")
    if plain_secret.startswith(_MFA_ENC_PREFIX):
        return plain_secret
    enc_key, mac_key = _derive_mfa_keys()
    nonce = secrets.token_bytes(16)
    pt = plain_secret.encode("utf-8")
    ks = _mfa_keystream(enc_key, nonce, len(pt))
    ct = bytes(a ^ b for a, b in zip(pt, ks))
    tag = hmac.new(mac_key, b"v1" + nonce + ct, hashlib.sha256).digest()
    token = base64.urlsafe_b64encode(nonce + ct + tag).decode("ascii")
    return f"{_MFA_ENC_PREFIX}{token}"


def decrypt_mfa_secret(stored_secret: Optional[str]) -> Optional[str]:
    """
    Decrypt a stored MFA secret after verifying its HMAC-SHA256 authentication tag.
    Supports both encrypted (`enc:v1:...`) and legacy plaintext Base32 secrets seamlessly.
    """
    if not stored_secret:
        return None
    if stored_secret.startswith(_MFA_ENC_PREFIX):
        try:
            raw = base64.urlsafe_b64decode(stored_secret[len(_MFA_ENC_PREFIX):].encode("ascii"))
            if len(raw) < 16 + 32 + 1:
                return None
            nonce, ct, tag = raw[:16], raw[16:-32], raw[-32:]
            enc_key, mac_key = _derive_mfa_keys()
            expected_tag = hmac.new(mac_key, b"v1" + nonce + ct, hashlib.sha256).digest()
            if not hmac.compare_digest(tag, expected_tag):
                return None
            ks = _mfa_keystream(enc_key, nonce, len(ct))
            pt = bytes(a ^ b for a, b in zip(ct, ks))
            return pt.decode("utf-8")
        except Exception:
            return None
    return stored_secret


def generate_totp_secret(nbytes: int = 20) -> str:
    """Generate a random Base32-encoded TOTP shared secret (160 bits)."""
    raw = secrets.token_bytes(nbytes)
    return base64.b32encode(raw).decode("ascii").rstrip("=")


def get_totp_provisioning_uri(secret: str, email: str, issuer: str = "Parallax") -> str:
    """Build standard otpauth:// URI for authenticator apps (Google Authenticator, Authy, etc.)."""
    label = quote(f"{issuer}:{email}")
    iss = quote(issuer)
    return f"otpauth://totp/{label}?secret={secret}&issuer={iss}&algorithm=SHA1&digits=6&period=30"


def _decode_base32_secret(secret: str) -> bytes:
    clean = secret.strip().replace(" ", "").upper()
    pad_len = (-len(clean)) % 8
    return base64.b32decode(clean + ("=" * pad_len), casefold=True)


def generate_totp_code(
    secret: str,
    for_time: Optional[int] = None,
    interval: int = 30,
    digits: int = 6,
) -> str:
    """Compute a 6-digit RFC 6238 TOTP code."""
    key = _decode_base32_secret(secret)
    ts = int(time.time()) if for_time is None else int(for_time)
    counter = ts // interval
    msg = struct.pack(">Q", counter)
    digest = hmac.new(key, msg, hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code_int = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(code_int % (10 ** digits)).zfill(digits)


def verify_totp_code(
    secret: str,
    code: str,
    window: int = 1,
    interval: int = 30,
    for_time: Optional[int] = None,
) -> bool:
    """Verify a TOTP code within +/- `window` time steps using constant-time comparison."""
    if not secret or not code:
        return False
    clean_code = code.strip().replace(" ", "")
    if not clean_code.isdigit() or len(clean_code) != 6:
        return False

    ts = int(time.time()) if for_time is None else int(for_time)
    for step in range(-window, window + 1):
        try:
            expected = generate_totp_code(secret, for_time=ts + (step * interval), interval=interval)
        except Exception:
            return False
        if hmac.compare_digest(expected, clean_code):
            return True
    return False


# ==============================================================================
# Google ID Token Cryptographic Verification
# ==============================================================================

def verify_google_id_token(credential: str, expected_client_id: str) -> dict[str, Any]:
    """
    Cryptographically verify a Google Identity Services ID token (RS256)
    against Google's official JWKS certificates.

    Validates:
    - Cryptographic signature against Google JWKS
    - Audience (`aud`) matches expected_client_id
    - Issuer (`iss`) is accounts.google.com or https://accounts.google.com
    - Expiration (`exp`) has not elapsed
    - `email_verified` is True
    - `sub` and `email` are present
    """
    global _google_jwk_client
    if not credential or not expected_client_id:
        raise ValueError("Missing Google ID token or client ID.")

    if _google_jwk_client is None:
        _google_jwk_client = jwt.PyJWKClient(GOOGLE_JWKS_URL)

    signing_key = _google_jwk_client.get_signing_key_from_jwt(credential)
    claims = jwt.decode(
        credential,
        signing_key.key,
        algorithms=["RS256"],
        audience=expected_client_id,
        options={"verify_exp": True, "verify_aud": True, "verify_signature": True},
    )

    if claims.get("iss") not in GOOGLE_ISSUERS:
        raise ValueError("Invalid Google token issuer.")
    if not claims.get("email_verified", False):
        raise ValueError("Google account email is not verified.")
    if not claims.get("sub") or not claims.get("email"):
        raise ValueError("Google token missing required subject or email claims.")

    return claims
