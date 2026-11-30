"""
Authentication and Session Management Service.
"""

from datetime import datetime, timezone, timedelta
from typing import Optional
from sqlalchemy import select, and_, func
from sqlalchemy.orm import Session
from fastapi import HTTPException, status

from app.core.config import settings
from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    generate_secure_token,
    hash_token,
)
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


class AuthService:
    """Service handling all authentication, registration, token rotation, and password resets."""

    @staticmethod
    def register_user(
        db: Session,
        req: UserRegisterRequest,
        role: UserRole = UserRole.USER,
    ) -> User:
        """
        Self-register a new user. Always defaults to USER role.
        """
        existing = db.execute(
            select(User).where(func.lower(User.email) == req.email.lower().strip())
        ).scalar_one_or_none()

        if existing:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user with this email address already exists.",
            )

        new_user = User(
            email=req.email.lower().strip(),
            password_hash=hash_password(req.password),
            display_name=req.display_name.strip(),
            role=role,
            account_status=AccountStatus.ACTIVE,
            email_verified_at=None,
        )
        db.add(new_user)
        db.flush()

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
    def authenticate_user(
        db: Session,
        req: UserLoginRequest,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> TokenResponse:
        """
        Authenticate user credentials and create a new session with rotating refresh token.
        """
        user = db.execute(
            select(User).where(func.lower(User.email) == req.email.lower().strip())
        ).scalar_one_or_none()

        if not user or not verify_password(req.password, user.password_hash):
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

        now = datetime.now(timezone.utc)
        user.last_login_at = now

        # Create refresh token & session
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
            revoked_at=None,
        )
        db.add(session)
        db.commit()

        # Create short-lived JWT access token
        access_token = create_access_token(
            subject=str(user.id),
            role=user.role.value if hasattr(user.role, "value") else str(user.role),
            extra_claims={"email": user.email, "name": user.display_name},
        )

        return TokenResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            refresh_token=raw_refresh_token,
            user=UserPublicResponse(
                id=user.id,
                email=user.email,
                display_name=user.display_name,
                role=user.role.value if hasattr(user.role, "value") else str(user.role),
                account_status=user.account_status.value if hasattr(user.account_status, "value") else str(user.account_status),
                is_verified=user.email_verified_at is not None,
                auth_provider=user.auth_provider,
                avatar_url=user.avatar_url,
                created_at=user.created_at,
                last_login_at=user.last_login_at,
            ),
        )

    @staticmethod
    def refresh_access_token(
        db: Session,
        raw_refresh_token: str,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> TokenResponse:
        """
        Validate refresh token, rotate it, and issue a fresh JWT access token.
        """
        hashed_refresh = hash_token(raw_refresh_token)
        now = datetime.now(timezone.utc)

        session = db.execute(
            select(UserSession).where(
                UserSession.refresh_token_hash == hashed_refresh,
                UserSession.revoked_at.is_(None),
                UserSession.expires_at > now,
            )
        ).scalar_one_or_none()

        if not session:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid, expired, or revoked refresh token.",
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

        # Rotate refresh token
        new_raw_refresh = generate_secure_token(48)
        session.refresh_token_hash = hash_token(new_raw_refresh)
        session.expires_at = now + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
        session.last_used_at = now
        if ip_address:
            session.ip_address = ip_address
        if user_agent:
            session.user_agent = user_agent

        db.commit()

        access_token = create_access_token(
            subject=str(user.id),
            role=user.role.value if hasattr(user.role, "value") else str(user.role),
            extra_claims={"email": user.email, "name": user.display_name},
        )

        return TokenResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            refresh_token=new_raw_refresh,
            user=UserPublicResponse(
                id=user.id,
                email=user.email,
                display_name=user.display_name,
                role=user.role.value if hasattr(user.role, "value") else str(user.role),
                account_status=user.account_status.value if hasattr(user.account_status, "value") else str(user.account_status),
                is_verified=user.email_verified_at is not None,
                auth_provider=user.auth_provider,
                avatar_url=user.avatar_url,
                created_at=user.created_at,
                last_login_at=user.last_login_at,
            ),
        )

    @staticmethod
    def revoke_session(db: Session, raw_refresh_token: str) -> bool:
        """
        Revoke an active refresh session on logout.
        """
        hashed_refresh = hash_token(raw_refresh_token)
        now = datetime.now(timezone.utc)
        session = db.execute(
            select(UserSession).where(UserSession.refresh_token_hash == hashed_refresh)
        ).scalar_one_or_none()

        if session:
            session.revoked_at = now
            db.commit()
            return True
        return False

    @staticmethod
    def revoke_all_user_sessions(db: Session, user_id: int) -> int:
        """
        Revoke all active sessions for a user.
        """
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
    def create_password_reset_token(db: Session, email: str) -> Optional[str]:
        """
        Create a single-use password reset token if user exists.
        """
        user = db.execute(
            select(User).where(func.lower(User.email) == email.lower().strip())
        ).scalar_one_or_none()

        if not user or user.account_status == AccountStatus.SUSPENDED:
            return None

        # Invalidate previous unused reset tokens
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
        hashed_t = hash_token(raw_token)
        expires_at = now + timedelta(hours=settings.PASSWORD_RESET_TOKEN_EXPIRE_HOURS)

        reset_record = PasswordResetToken(
            user_id=user.id,
            token_hash=hashed_t,
            expires_at=expires_at,
            used_at=None,
        )
        db.add(reset_record)
        db.commit()
        return raw_token

    @staticmethod
    def reset_password_with_token(
        db: Session, raw_token: str, new_password: str
    ) -> bool:
        """
        Validate single-use reset token and update user password.
        """
        hashed_t = hash_token(raw_token)
        now = datetime.now(timezone.utc)

        token_record = db.execute(
            select(PasswordResetToken).where(
                PasswordResetToken.token_hash == hashed_t,
                PasswordResetToken.used_at.is_(None),
                PasswordResetToken.expires_at > now,
            )
        ).scalar_one_or_none()

        if not token_record:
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
        google_id: Optional[str] = None,
        avatar_url: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
    ) -> TokenResponse:
        """
        Authenticate or automatically register a user via Google Sign-In.
        Stores and tracks Google OAuth credentials and metadata in the database.
        """
        clean_email = email.lower().strip()
        now = datetime.now(timezone.utc)

        # Check if user already exists
        user = db.execute(
            select(User).where(func.lower(User.email) == clean_email)
        ).scalar_one_or_none()

        if user:
            # Update Google metadata if linking or re-logging in
            if not user.provider_user_id and google_id:
                user.provider_user_id = google_id
            if avatar_url:
                user.avatar_url = avatar_url
            if not user.email_verified_at:
                user.email_verified_at = now
            user.last_login_at = now
        else:
            # Auto-register new Google user with USER role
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

            # Create default preferences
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

        # Create refresh session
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
            revoked_at=None,
        )
        db.add(session)
        db.commit()
        db.refresh(user)

        # Create short-lived JWT access token
        access_token = create_access_token(
            subject=str(user.id),
            role=user.role.value if hasattr(user.role, "value") else str(user.role),
            extra_claims={
                "email": user.email,
                "name": user.display_name,
                "provider": "google",
            },
        )

        return TokenResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            refresh_token=raw_refresh_token,
            user=UserPublicResponse(
                id=user.id,
                email=user.email,
                display_name=user.display_name,
                role=user.role.value if hasattr(user.role, "value") else str(user.role),
                account_status=user.account_status.value if hasattr(user.account_status, "value") else str(user.account_status),
                is_verified=user.email_verified_at is not None,
                auth_provider=user.auth_provider,
                avatar_url=user.avatar_url,
                created_at=user.created_at,
                last_login_at=user.last_login_at,
            ),
        )
