"""
Authentication, MFA, and Session Management Service.

Implements:
- Public self-registration (strictly USER role, Argon2id hashing)
- Email/password login with brute-force lockout and optional TOTP MFA challenge
- Refresh-token rotation with OAuth 2.0 reuse/replay detection (revokes all sessions on replay)
- Session revocation tied to JWT `sid`
- Single-use, time-limited email verification and password reset tokens
- Secure Google OAuth authentication (verified ID tokens only; no automatic local takeover; no MFA bypass)
"""

from datetime import datetime, timezone, timedelta
from typing import Optional
from sqlalchemy import select, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from app.core.config import settings
from app.core.rate_limit import rate_limiter
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_mfa_challenge_token,
    decode_mfa_challenge_token,
    generate_secure_token,
    generate_totp_secret,
    get_totp_provisioning_uri,
    verify_totp_code,
    encrypt_mfa_secret,
    decrypt_mfa_secret,
    hash_token,
)
from app.models.admin import AdminAuditLog
from app.models.user import (
    User,
    UserRole,
    AccountStatus,
    UserSession,
    PasswordResetToken,
    EmailVerificationToken,
)
from app.models.workspace import UserPreferences
from app.schemas.auth import (
    UserRegisterRequest,
    UserLoginRequest,
    TokenResponse,
    UserPublicResponse,
)


def _to_public_user(user: User) -> UserPublicResponse:
    return UserPublicResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role.value if hasattr(user.role, "value") else str(user.role),
        account_status=user.account_status.value if hasattr(user.account_status, "value") else str(user.account_status),
        is_verified=user.email_verified_at is not None,
        mfa_enabled=bool(user.mfa_enabled),
        auth_provider=user.auth_provider or "local",
        avatar_url=user.avatar_url,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


MFA_PENDING_EXPIRE_MINUTES = 15


def _record_security_audit(
    db: Session,
    actor_user_id: int,
    action: str,
    details: str,
    ip_address: Optional[str] = None,
    request_id: Optional[str] = None,
) -> None:
    """Persist a security-sensitive MFA/auth audit record in the current transaction."""
    safe_req_id = (request_id or "")[:64] or None
    db.add(
        AdminAuditLog(
            actor_user_id=actor_user_id,
            action=action,
            resource_type="user_mfa",
            resource_id=str(actor_user_id),
            sanitized_change_summary=details,
            ip_address=(ip_address or "")[:64] or None,
            request_id=safe_req_id,
        )
    )


def _issue_session_and_tokens(
    db: Session,
    user: User,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    mfa_verified: bool = False,
    provider: str = "local",
) -> TokenResponse:
    now = datetime.now(timezone.utc)
    user.last_login_at = now

    raw_refresh_token = generate_secure_token(48)
    hashed_refresh = hash_token(raw_refresh_token)
    refresh_expires = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)

    session = UserSession(
        user_id=user.id,
        refresh_token_hash=hashed_refresh,
        ip_address=ip_address,
        user_agent=user_agent,
        expires_at=refresh_expires,
        last_used_at=now,
        mfa_verified=bool(mfa_verified),
        revoked_at=None,
    )
    db.add(session)
    db.flush()

    access_token = create_access_token(
        subject=str(user.id),
        role=user.role.value if hasattr(user.role, "value") else str(user.role),
        extra_claims={
            "email": user.email,
            "name": user.display_name,
            "sid": session.id,
            "mfa_verified": bool(session.mfa_verified),
            "provider": provider,
        },
    )

    db.commit()
    db.refresh(user)

    return TokenResponse(
        access_token=access_token,
        token_type="bearer",
        expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        refresh_token=raw_refresh_token,
        user=_to_public_user(user),
    )


from app.services.error_monitoring import capture_service_errors


class AuthService:
    """Service handling authentication, MFA, token rotation, replay detection, and resets."""

    @staticmethod
    def register_user(
        db: Session,
        req: UserRegisterRequest,
        role: UserRole = UserRole.USER,
    ) -> User:
        """Self-register a new user. Public registration always assigns USER role."""
        clean_email = req.email.lower().strip()
        existing = db.execute(
            select(User).where(func.lower(User.email) == clean_email)
        ).scalar_one_or_none()

        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Unable to complete registration with this email address.",
            )

        new_user = User(
            email=clean_email,
            password_hash=hash_password(req.password),
            display_name=req.display_name.strip(),
            role=role,
            account_status=AccountStatus.ACTIVE,
            email_verified_at=None,
            auth_provider="local",
        )
        db.add(new_user)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Unable to complete registration with this email address.",
            )

        pref = UserPreferences(
            user_id=new_user.id,
            theme="system",
            preferred_language="en",
            timezone="UTC",
            personalization_enabled=True,
            email_notifications=True,
        )
        db.add(pref)
        db.commit()
        db.refresh(new_user)
        return new_user

    @staticmethod
    @capture_service_errors("auth", error_code="AUTH_LOGIN_ERROR")
    def authenticate_user(
        db: Session,
        req: UserLoginRequest,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> TokenResponse:
        """
        Authenticate user credentials with brute-force lockout and optional TOTP MFA.
        """
        clean_email = req.email.lower().strip()
        lock_key = f"login:{ip_address or 'unknown'}:{clean_email}"

        locked, retry_after = rate_limiter.is_login_locked(lock_key)
        if locked:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed login attempts. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

        user = db.execute(
            select(User).where(func.lower(User.email) == clean_email)
        ).scalar_one_or_none()

        if not user or not verify_password(req.password, user.password_hash):
            rate_limiter.record_login_failure(lock_key)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid email or password.",
                headers={"WWW-Authenticate": "Bearer"},
            )

        if user.account_status == AccountStatus.SUSPENDED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account has been suspended. Please contact administration.",
            )

        # Enforce MFA if enabled on the account
        mfa_verified = False
        if user.mfa_enabled:
            if not req.mfa_code:
                challenge_token = create_mfa_challenge_token(user.id, provider="local")
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "message": "MFA verification required.",
                        "mfa_required": True,
                        "mfa_token": challenge_token,
                    },
                )
            active_secret = decrypt_mfa_secret(user.mfa_secret)
            if not active_secret or not verify_totp_code(active_secret, req.mfa_code):
                rate_limiter.record_login_failure(lock_key)
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Invalid MFA verification code.",
                )
            mfa_verified = True

        rate_limiter.clear_login_failures(lock_key)
        return _issue_session_and_tokens(
            db,
            user,
            ip_address=ip_address,
            user_agent=user_agent,
            mfa_verified=mfa_verified,
            provider="local",
        )

    @staticmethod
    def verify_mfa_challenge(
        db: Session,
        mfa_token: str,
        code: str,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> TokenResponse:
        """Complete an MFA login challenge with a 6-digit TOTP code and brute-force lockout."""
        payload = decode_mfa_challenge_token(mfa_token)
        if not payload or not payload.get("sub"):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired MFA challenge token.",
            )

        user_id = int(payload["sub"])
        lock_key = f"mfa_challenge:{ip_address or 'unknown'}:{user_id}"
        locked, retry_after = rate_limiter.is_login_locked(lock_key)
        if locked:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many failed MFA verification attempts. Please try again later.",
                headers={"Retry-After": str(retry_after)},
            )

        user = db.execute(
            select(User).where(User.id == user_id)
        ).scalar_one_or_none()
        if not user or user.account_status == AccountStatus.SUSPENDED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account unavailable or suspended.",
            )

        active_secret = decrypt_mfa_secret(user.mfa_secret)
        if not user.mfa_enabled or not active_secret or not verify_totp_code(active_secret, code):
            rate_limiter.record_login_failure(lock_key)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid MFA verification code.",
            )

        rate_limiter.clear_login_failures(lock_key)
        return _issue_session_and_tokens(
            db,
            user,
            ip_address=ip_address,
            user_agent=user_agent,
            mfa_verified=True,
            provider=payload.get("provider", "local"),
        )

    @staticmethod
    def setup_mfa(
        db: Session,
        user: User,
        current_password: Optional[str] = None,
        current_code: Optional[str] = None,
        ip_address: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> tuple[str, str]:
        """
        Stage a new TOTP secret in `pending_mfa_secret` with a 15-minute expiry.
        NEVER disables or overwrites an already-active `mfa_secret`.
        If MFA is already enabled, requires reauthentication (`current_password`) AND
        verification of the existing MFA factor (`current_code`) before staging replacement.
        """
        stmt = select(User).where(User.id == user.id)
        if db.bind and db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        locked_user = db.execute(stmt).scalar_one()

        is_replacement = bool(locked_user.mfa_enabled)
        if is_replacement:
            if not current_password or not current_code:
                _record_security_audit(
                    db,
                    locked_user.id,
                    "mfa_setup_denied",
                    "Attempted to replace active MFA without current password and TOTP verification.",
                    ip_address=ip_address,
                    request_id=request_id,
                )
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="MFA is already active. Current password and active TOTP code are required to replace MFA.",
                )
            if not verify_password(current_password, locked_user.password_hash):
                _record_security_audit(
                    db,
                    locked_user.id,
                    "mfa_setup_denied",
                    "Active MFA replacement denied due to invalid current password.",
                    ip_address=ip_address,
                    request_id=request_id,
                )
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Current password is incorrect.",
                )
            active_secret = decrypt_mfa_secret(locked_user.mfa_secret)
            if not active_secret or not verify_totp_code(active_secret, current_code):
                _record_security_audit(
                    db,
                    locked_user.id,
                    "mfa_setup_denied",
                    "Active MFA replacement denied due to invalid existing TOTP code.",
                    ip_address=ip_address,
                    request_id=request_id,
                )
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Invalid active MFA verification code.",
                )

        now = datetime.now(timezone.utc)
        plain_secret = generate_totp_secret()
        locked_user.pending_mfa_secret = encrypt_mfa_secret(plain_secret)
        locked_user.pending_mfa_expires_at = now + timedelta(minutes=MFA_PENDING_EXPIRE_MINUTES)
        _record_security_audit(
            db,
            locked_user.id,
            "mfa_replacement_initiated" if is_replacement else "mfa_setup_initiated",
            "Staged pending TOTP secret (active MFA unchanged until verified).",
            ip_address=ip_address,
            request_id=request_id,
        )
        db.commit()
        uri = get_totp_provisioning_uri(plain_secret, locked_user.email)
        return plain_secret, uri

    @staticmethod
    def enable_mfa(
        db: Session,
        user: User,
        code: str,
        current_session_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> bool:
        """
        Verify a live TOTP code against `pending_mfa_secret` and atomically promote it to
        active `mfa_secret`. Revokes other active sessions so pre-MFA sessions cannot persist.
        """
        stmt = select(User).where(User.id == user.id)
        if db.bind and db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        locked_user = db.execute(stmt).scalar_one()

        if not locked_user.pending_mfa_secret:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="MFA setup has not been initiated.",
            )

        now = datetime.now(timezone.utc)
        exp = locked_user.pending_mfa_expires_at
        if exp is not None:
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= now:
                locked_user.pending_mfa_secret = None
                locked_user.pending_mfa_expires_at = None
                _record_security_audit(
                    db,
                    locked_user.id,
                    "mfa_enrollment_expired",
                    "Pending MFA enrollment expired before verification.",
                    ip_address=ip_address,
                    request_id=request_id,
                )
                db.commit()
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="MFA enrollment has expired. Please initiate MFA setup again.",
                )

        pending_plain = decrypt_mfa_secret(locked_user.pending_mfa_secret)
        if not pending_plain or not verify_totp_code(pending_plain, code):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid TOTP code. Please verify your authenticator clock and retry.",
            )

        was_enabled = bool(locked_user.mfa_enabled)
        locked_user.mfa_secret = locked_user.pending_mfa_secret
        locked_user.pending_mfa_secret = None
        locked_user.pending_mfa_expires_at = None
        locked_user.mfa_enabled = True

        # Revoke all other active sessions so pre-MFA or stale sessions cannot continue.
        # On initial enrollment, keep current session mfa_verified=False so admin routes
        # require an explicit MFA login challenge.
        other_sessions = db.execute(
            select(UserSession).where(
                UserSession.user_id == locked_user.id,
                UserSession.revoked_at.is_(None),
            )
        ).scalars().all()
        for sess in other_sessions:
            if current_session_id is not None and sess.id == current_session_id:
                if not was_enabled:
                    sess.mfa_verified = False
                continue
            sess.revoked_at = now

        _record_security_audit(
            db,
            locked_user.id,
            "mfa_replaced" if was_enabled else "mfa_enabled",
            "Verified TOTP enrollment and promoted pending secret to active MFA.",
            ip_address=ip_address,
            request_id=request_id,
        )
        db.commit()
        return True

    @staticmethod
    def disable_mfa(
        db: Session,
        user: User,
        current_password: str,
        code: str,
        current_session_id: Optional[int] = None,
        ip_address: Optional[str] = None,
        request_id: Optional[str] = None,
    ) -> bool:
        """Disable MFA after validating both password and live TOTP code."""
        if not verify_password(current_password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect.",
            )
        active_secret = decrypt_mfa_secret(user.mfa_secret)
        if not user.mfa_enabled or not active_secret or not verify_totp_code(active_secret, code):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid MFA verification code.",
            )
        now = datetime.now(timezone.utc)
        user.mfa_enabled = False
        user.mfa_secret = None
        user.pending_mfa_secret = None
        user.pending_mfa_expires_at = None

        # Downgrade current session and revoke all other sessions on MFA removal
        sessions = db.execute(
            select(UserSession).where(
                UserSession.user_id == user.id,
                UserSession.revoked_at.is_(None),
            )
        ).scalars().all()
        for sess in sessions:
            sess.mfa_verified = False
            if current_session_id is None or sess.id != current_session_id:
                sess.revoked_at = now

        _record_security_audit(
            db,
            user.id,
            "mfa_disabled",
            "Disabled active TOTP MFA and invalidated other active sessions.",
            ip_address=ip_address,
            request_id=request_id,
        )
        db.commit()
        return True

    @staticmethod
    def refresh_access_token(
        db: Session,
        raw_refresh_token: str,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> TokenResponse:
        """
        Validate refresh token, detect replay of already-revoked tokens
        (revoking ALL user sessions on replay), rotate into a fresh UserSession,
        and issue a fresh JWT access token preserving the session's actual MFA state.
        """
        hashed_refresh = hash_token(raw_refresh_token)
        now = datetime.now(timezone.utc)

        stmt = select(UserSession).where(UserSession.refresh_token_hash == hashed_refresh)
        if db.bind and db.bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update()
        session = db.execute(stmt).scalar_one_or_none()

        if not session:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid, expired, or revoked refresh token.",
            )

        # Replay detection: if a previously revoked/rotated token is presented again,
        # treat the session chain as compromised and revoke ALL sessions for this user.
        if session.revoked_at is not None:
            AuthService.revoke_all_user_sessions(db, session.user_id)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token replay detected. All active sessions have been revoked.",
            )

        exp = session.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            session.revoked_at = now
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Refresh token expired.",
            )

        user = db.execute(
            select(User).where(User.id == session.user_id)
        ).scalar_one_or_none()

        if not user or user.account_status == AccountStatus.SUSPENDED:
            session.revoked_at = now
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="User account is inactive or suspended.",
            )

        # Preserve actual session-level MFA verification; NEVER elevate from user.mfa_enabled.
        session_mfa_verified = bool(session.mfa_verified) and bool(user.mfa_enabled)

        # Rotate by revoking the used session row and creating a fresh one so the
        # old refresh_token_hash remains recorded for replay detection.
        session.revoked_at = now
        session.last_used_at = now

        return _issue_session_and_tokens(
            db,
            user,
            ip_address=ip_address or session.ip_address,
            user_agent=user_agent or session.user_agent,
            mfa_verified=session_mfa_verified,
            provider=user.auth_provider or "local",
        )

    @staticmethod
    def revoke_session(db: Session, raw_refresh_token: str) -> bool:
        """Revoke an active refresh session on logout."""
        hashed_refresh = hash_token(raw_refresh_token)
        now = datetime.now(timezone.utc)
        session = db.execute(
            select(UserSession).where(UserSession.refresh_token_hash == hashed_refresh)
        ).scalar_one_or_none()

        if session and session.revoked_at is None:
            session.revoked_at = now
            db.commit()
            return True
        return False

    @staticmethod
    def revoke_all_user_sessions(db: Session, user_id: int) -> int:
        """Revoke all active sessions for a user."""
        now = datetime.now(timezone.utc)
        sessions = db.execute(
            select(UserSession).where(
                UserSession.user_id == user_id,
                UserSession.revoked_at.is_(None),
            )
        ).scalars().all()

        count = len(sessions)
        for s in sessions:
            s.revoked_at = now
        db.commit()
        return count

    @staticmethod
    def create_email_verification_token(db: Session, user: User) -> str:
        """Create a single-use, time-limited email verification token."""
        now = datetime.now(timezone.utc)
        existing_tokens = db.execute(
            select(EmailVerificationToken).where(
                EmailVerificationToken.user_id == user.id,
                EmailVerificationToken.used_at.is_(None),
            )
        ).scalars().all()
        for t in existing_tokens:
            t.used_at = now

        raw_token = generate_secure_token(32)
        record = EmailVerificationToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=now + timedelta(hours=settings.EMAIL_VERIFY_TOKEN_EXPIRE_HOURS),
            used_at=None,
        )
        db.add(record)
        db.commit()
        return raw_token

    @staticmethod
    def verify_email_token(db: Session, raw_token: str) -> User:
        """Validate single-use verification token and mark user email verified."""
        hashed_t = hash_token(raw_token)
        now = datetime.now(timezone.utc)
        record = db.execute(
            select(EmailVerificationToken).where(
                EmailVerificationToken.token_hash == hashed_t,
                EmailVerificationToken.used_at.is_(None),
            )
        ).scalar_one_or_none()

        if not record:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or already used verification token.",
            )
        exp = record.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Verification token has expired.",
            )

        user = db.execute(select(User).where(User.id == record.user_id)).scalar_one_or_none()
        if not user or user.account_status == AccountStatus.SUSPENDED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Account cannot be verified.",
            )

        record.used_at = now
        user.email_verified_at = now
        db.commit()
        db.refresh(user)
        return user

    @staticmethod
    def create_password_reset_token(db: Session, email: str) -> Optional[str]:
        """Create a single-use password reset token if user exists."""
        user = db.execute(
            select(User).where(func.lower(User.email) == email.lower().strip())
        ).scalar_one_or_none()

        if not user or user.account_status == AccountStatus.SUSPENDED:
            return None

        now = datetime.now(timezone.utc)
        existing_tokens = db.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.user_id == user.id,
                PasswordResetToken.used_at.is_(None),
            )
        ).scalars().all()
        for t in existing_tokens:
            t.used_at = now

        raw_token = generate_secure_token(32)
        reset_record = PasswordResetToken(
            user_id=user.id,
            token_hash=hash_token(raw_token),
            expires_at=now + timedelta(hours=settings.PASSWORD_RESET_TOKEN_EXPIRE_HOURS),
            used_at=None,
        )
        db.add(reset_record)
        db.commit()
        return raw_token

    @staticmethod
    def reset_password_with_token(
        db: Session, raw_token: str, new_password: str
    ) -> bool:
        """Validate single-use reset token, update user password, and revoke all sessions."""
        hashed_t = hash_token(raw_token)
        now = datetime.now(timezone.utc)

        token_record = db.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == hashed_t,
                PasswordResetToken.used_at.is_(None),
            )
        ).scalar_one_or_none()

        if not token_record:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid, expired, or already used password reset token.",
            )

        exp = token_record.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp <= now:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid, expired, or already used password reset token.",
            )

        user = db.execute(
            select(User).where(User.id == token_record.user_id)
        ).scalar_one_or_none()

        if not user or user.account_status == AccountStatus.SUSPENDED:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="User account cannot be updated.",
            )

        user.password_hash = hash_password(new_password)
        token_record.used_at = now
        AuthService.revoke_all_user_sessions(db, user.id)
        db.commit()
        return True

    @staticmethod
    def authenticate_google_user(
        db: Session,
        email: str,
        display_name: str,
        google_id: str,
        avatar_url: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> TokenResponse:
        """
        Authenticate or register a user using cryptographically verified Google claims.

        Security guarantees:
        - Looks up by immutable Google `sub` (`provider_user_id`) first to prevent duplicates.
        - Does NOT auto-link or take over an existing local password account by email match.
        - Always assigns USER role to newly created Google users.
        - Never bypasses administrator or user MFA when `mfa_enabled` is True.
        """
        if not google_id or not email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Verified Google subject and email are required.",
            )

        clean_email = email.lower().strip()
        now = datetime.now(timezone.utc)

        # 1. Lookup by immutable Google subject ID first
        user = db.execute(
            select(User).where(User.provider_user_id == google_id)
        ).scalar_one_or_none()

        if user:
            if avatar_url:
                user.avatar_url = avatar_url
            if not user.email_verified_at:
                user.email_verified_at = now
        else:
            # 2. Prevent account takeover via unlinked email collision
            existing_by_email = db.execute(
                select(User).where(func.lower(User.email) == clean_email)
            ).scalar_one_or_none()

            if existing_by_email:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "An account with this email already exists. "
                        "Sign in with your password and explicitly link Google from account settings."
                    ),
                )

            # 3. Create brand-new Google user with strictly USER role
            random_pw = generate_secure_token(32)
            user = User(
                email=clean_email,
                password_hash=hash_password(random_pw),
                display_name=display_name.strip() if display_name else clean_email.split("@")[0],
                role=UserRole.USER,
                account_status=AccountStatus.ACTIVE,
                email_verified_at=now,
                last_login_at=now,
                auth_provider="google",
                provider_user_id=google_id,
                avatar_url=avatar_url,
            )
            db.add(user)
            db.flush()

            pref = UserPreferences(
                user_id=user.id,
                theme="system",
                preferred_language="en",
                timezone="UTC",
                personalization_enabled=True,
                email_notifications=True,
            )
            db.add(pref)

        if user.account_status == AccountStatus.SUSPENDED:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Your account has been suspended. Please contact administration.",
            )

        # Never allow Google login to bypass MFA (especially for administrators)
        if user.mfa_enabled:
            db.commit()
            challenge_token = create_mfa_challenge_token(user.id, provider="google")
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail={
                    "message": "MFA verification required.",
                    "mfa_required": True,
                    "mfa_token": challenge_token,
                },
            )

        return _issue_session_and_tokens(
            db,
            user,
            ip_address=ip_address,
            user_agent=user_agent,
            mfa_verified=False,
            provider="google",
        )

    @staticmethod
    def link_google_account(
        db: Session,
        user: User,
        current_password: str,
        google_id: str,
        google_email: str,
        avatar_url: Optional[str] = None,
    ) -> User:
        """Explicitly link a verified Google identity to an authenticated local account."""
        if not verify_password(current_password, user.password_hash):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Current password is incorrect.",
            )
        if google_email.lower().strip() != user.email.lower().strip():
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Google account email must match your registered account email.",
            )

        existing_link = db.execute(
            select(User).where(User.provider_user_id == google_id, User.id != user.id)
        ).scalar_one_or_none()
        if existing_link:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This Google account is already linked to another user.",
            )

        user.provider_user_id = google_id
        if avatar_url:
            user.avatar_url = avatar_url
        if not user.email_verified_at:
            user.email_verified_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(user)
        return user
