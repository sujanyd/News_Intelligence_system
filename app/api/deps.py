"""
FastAPI Dependencies for Authentication, Session Validation, Roles, and Permissions.
"""

from datetime import datetime, timezone
from typing import Optional
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.core.security import decode_access_token
from app.models.user import User, UserRole, AccountStatus, UserSession

# HTTP Bearer scheme (auto_error=False allows optional authentication endpoints)
security_scheme = HTTPBearer(auto_error=False)


def _ensure_session_active(db: Session, payload: dict) -> bool:
    """
    If the JWT includes a session ID (`sid`), verify that the corresponding
    UserSession has not been revoked or expired.
    """
    sid = payload.get("sid")
    if sid is None:
        return True
    try:
        sid_int = int(sid)
    except (ValueError, TypeError):
        return False

    session = db.execute(
        select(UserSession).where(UserSession.id == sid_int)
    ).scalar_one_or_none()
    if not session or session.revoked_at is not None:
        return False
    now = datetime.now(timezone.utc)
    exp = session.expires_at
    if exp is not None:
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            return False
    return True


def get_current_user_optional(
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: Session = Depends(get_db),
) -> Optional[User]:
    """
    Returns the current authenticated user if a valid bearer token is present.
    Returns None if no token is provided, without raising an exception.
    """
    if not auth or not auth.credentials:
        return None

    payload = decode_access_token(auth.credentials)
    if not payload or not _ensure_session_active(db, payload):
        return None

    user_id = payload.get("sub")
    if not user_id:
        return None

    try:
        user_id_int = int(user_id)
    except (ValueError, TypeError):
        return None

    user = db.execute(select(User).where(User.id == user_id_int)).scalar_one_or_none()
    if not user or user.account_status == AccountStatus.SUSPENDED:
        return None

    return user


def get_current_user(
    request: Request,
    auth: Optional[HTTPAuthorizationCredentials] = Depends(security_scheme),
    db: Session = Depends(get_db),
) -> User:
    """
    Strict dependency requiring a valid JWT bearer token tied to an active session.
    Raises 401 if missing/invalid/revoked, or 403 if account is suspended.
    """
    if not auth or not auth.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Bearer token missing.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    payload = decode_access_token(auth.credentials)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not _ensure_session_active(db, payload):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked or expired. Please sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed token claims.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        user_id_int = int(user_id)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid user ID format in token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = db.execute(select(User).where(User.id == user_id_int)).scalar_one_or_none()
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User associated with this token no longer exists.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if user.account_status == AccountStatus.SUSPENDED:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is suspended.",
        )

    # Store decoded token claims on request.state for downstream MFA/audit checks
    request.state.token_payload = payload
    return user


def require_admin(
    request: Request,
    current_user: User = Depends(get_current_user),
) -> User:
    """
    Strict dependency requiring the user to have ADMIN role (and verified MFA if enabled).
    Raises 403 Forbidden if user is normal USER or MFA has not been satisfied.
    """
    if current_user.role != UserRole.ADMIN and str(current_user.role) != "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator privileges required.",
        )

    payload = getattr(request.state, "token_payload", {}) or {}
    if current_user.mfa_enabled and not payload.get("mfa_verified", False):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrator MFA verification required.",
        )
    return current_user


def require_admin_for_ops(
    admin: User = Depends(require_admin),
) -> User:
    """
    Administrative guard for operational write routes (news source mutations,
    manual ingestion runs, scheduler triggers). Enforced unconditionally at runtime.
    """
    return admin
