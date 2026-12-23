"""
Authentication Endpoints:
- Registration, Login, Token Refresh (HttpOnly cookie + CSRF), Logout, Logout-All
- Administrator/User TOTP MFA (Setup, Enable, Verify Challenge, Disable)
- Email Verification & Password Reset (without leaking tokens in production)
- Cryptographically verified Google OAuth (strictly disabled when unconfigured)
- Auth feature config discovery
"""

import hmac
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    verify_password,
    hash_password,
    generate_secure_token,
    verify_google_id_token,
)
from app.db.session import get_db
from app.api.deps import get_current_user
from app.models.user import User, UserSession
from app.services.auth_service import AuthService, _to_public_user
from app.services.email_service import (
    EmailDeliveryError,
    send_password_reset_email,
    send_verification_email,
)
from app.schemas.auth import (
    UserRegisterRequest,
    UserLoginRequest,
    TokenResponse,
    RefreshTokenRequest,
    PasswordResetRequest,
    PasswordResetConfirmRequest,
    EmailVerifyRequest,
    ChangePasswordRequest,
    UserPublicResponse,
    GoogleLoginRequest,
    GoogleLinkRequest,
    MFASetupRequest,
    MFASetupResponse,
    MFAVerifyCodeRequest,
    MFADisableRequest,
    MFAChallengeVerifyRequest,
    AuthConfigResponse,
    UserSessionResponse,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])


def _set_auth_cookies(response: Response, refresh_token: str) -> None:
    """Set HttpOnly refresh token cookie and readable CSRF double-submit cookie."""
    max_age = settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=refresh_token,
        httponly=True,
        secure=settings.effective_cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
        max_age=max_age,
        path="/",
    )
    csrf_token = generate_secure_token(24)
    response.set_cookie(
        key=settings.CSRF_COOKIE_NAME,
        value=csrf_token,
        httponly=False,
        secure=settings.effective_cookie_secure,
        samesite=settings.COOKIE_SAMESITE,
        max_age=max_age,
        path="/",
    )


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(key=settings.REFRESH_COOKIE_NAME, path="/")
    response.delete_cookie(key=settings.CSRF_COOKIE_NAME, path="/")


def _extract_refresh_token(request: Request, req: Optional[RefreshTokenRequest]) -> str:
    """
    Accept refresh token from JSON body (API clients) OR HttpOnly cookie (browser clients).
    When using the HttpOnly cookie, enforce double-submit CSRF header validation.
    """
    if req and req.refresh_token:
        return req.refresh_token

    cookie_token = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if cookie_token:
        csrf_cookie = request.cookies.get(settings.CSRF_COOKIE_NAME) or ""
        csrf_header = request.headers.get("x-csrf-token") or ""
        if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed.",
            )
        return cookie_token

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Refresh token missing.",
    )


@router.get("/config", response_model=AuthConfigResponse)
def get_auth_config():
    """Return safe public authentication feature flags."""
    return AuthConfigResponse(
        google_oauth_enabled=settings.google_oauth_enabled,
        google_client_id=settings.GOOGLE_CLIENT_ID if settings.google_oauth_enabled else None,
        email_delivery_configured=settings.email_provider_configured,
    )


@router.post("/register", response_model=UserPublicResponse, status_code=status.HTTP_201_CREATED)
def register(req: UserRegisterRequest, db: Session = Depends(get_db)):
    """Public self-registration. Always registers with role USER. Dispatches verification email if SMTP is configured."""
    user = AuthService.register_user(db, req)
    if settings.email_provider_configured:
        raw_token = AuthService.create_email_verification_token(db, user)
        try:
            send_verification_email(user.email, user.display_name, raw_token)
        except EmailDeliveryError:
            pass
    return _to_public_user(user)


@router.post("/login", response_model=TokenResponse)
def login(
    req: UserLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Authenticate email & password, returning JWT access token and setting HttpOnly refresh cookie."""
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    token_resp = AuthService.authenticate_user(
        db, req, ip_address=client_ip, user_agent=user_agent
    )
    _set_auth_cookies(response, token_resp.refresh_token)
    return token_resp


@router.post("/google", response_model=TokenResponse)
def google_auth(
    req: GoogleLoginRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """
    Authenticate or register via cryptographically verified Google Identity Services ID token.
    Strictly disabled (HTTP 503) when GOOGLE_CLIENT_ID is not configured.
    """
    if not settings.google_oauth_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google authentication is currently disabled. Configure GOOGLE_CLIENT_ID to activate.",
        )

    try:
        claims = verify_google_id_token(req.credential, settings.GOOGLE_CLIENT_ID)
    except Exception as exc:
        from app.services.error_monitoring import capture_exception
        capture_exception(
            exc,
            service="google_oauth",
            severity="warning",
            error_code="GOOGLE_ID_TOKEN_INVALID",
            http_method=request.method,
            http_path=request.url.path,
            http_status=401,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or unverified Google ID token.",
        )

    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    token_resp = AuthService.authenticate_google_user(
        db,
        email=str(claims["email"]),
        display_name=str(claims.get("name") or claims["email"].split("@")[0]),
        google_id=str(claims["sub"]),
        avatar_url=str(claims["picture"]) if claims.get("picture") else None,
        ip_address=client_ip,
        user_agent=user_agent,
    )
    _set_auth_cookies(response, token_resp.refresh_token)
    return token_resp


@router.post("/google/link", response_model=UserPublicResponse)
def link_google_account(
    req: GoogleLinkRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Explicitly link a verified Google account to the authenticated local user."""
    if not settings.google_oauth_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google authentication is currently disabled.",
        )
    try:
        claims = verify_google_id_token(req.credential, settings.GOOGLE_CLIENT_ID)
    except Exception as exc:
        from app.services.error_monitoring import capture_exception
        capture_exception(
            exc,
            service="google_oauth",
            severity="warning",
            error_code="GOOGLE_ID_TOKEN_INVALID",
            http_method=request.method,
            http_path=request.url.path,
            http_status=401,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or unverified Google ID token.",
        )

    user = AuthService.link_google_account(
        db,
        user=current_user,
        current_password=req.current_password,
        google_id=str(claims["sub"]),
        google_email=str(claims["email"]),
        avatar_url=str(claims["picture"]) if claims.get("picture") else None,
    )
    return _to_public_user(user)


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(
    request: Request,
    response: Response,
    req: Optional[RefreshTokenRequest] = None,
    db: Session = Depends(get_db),
):
    """Rotate refresh token (body or HttpOnly cookie + CSRF) and issue a fresh JWT access token."""
    raw_token = _extract_refresh_token(request, req)
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    token_resp = AuthService.refresh_access_token(
        db, raw_token, ip_address=client_ip, user_agent=user_agent
    )
    _set_auth_cookies(response, token_resp.refresh_token)
    return token_resp


@router.post("/logout", status_code=status.HTTP_200_OK)
def logout(
    request: Request,
    response: Response,
    req: Optional[RefreshTokenRequest] = None,
    db: Session = Depends(get_db),
):
    """Revoke the given refresh token session and clear auth cookies."""
    raw_token = None
    if req and req.refresh_token:
        raw_token = req.refresh_token
    elif request.cookies.get(settings.REFRESH_COOKIE_NAME):
        raw_token = _extract_refresh_token(request, req)

    if raw_token:
        AuthService.revoke_session(db, raw_token)
    _clear_auth_cookies(response)
    return {"message": "Logged out successfully."}


@router.post("/logout-all", status_code=status.HTTP_200_OK)
def logout_all(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke all active sessions for the authenticated user."""
    count = AuthService.revoke_all_user_sessions(db, current_user.id)
    _clear_auth_cookies(response)
    return {"message": f"Successfully revoked {count} active sessions."}


@router.get("/me", response_model=UserPublicResponse)
def get_current_user_profile(current_user: User = Depends(get_current_user)):
    """Retrieve authenticated user profile."""
    return _to_public_user(current_user)


@router.get("/sessions", response_model=List[UserSessionResponse])
def list_my_sessions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List the authenticated user's own login sessions."""
    rows = db.execute(
        select(UserSession)
        .where(UserSession.user_id == current_user.id)
        .order_by(UserSession.created_at.desc())
        .limit(25)
    ).scalars().all()
    return [
        UserSessionResponse(
            id=s.id,
            ip_address=s.ip_address,
            user_agent=s.user_agent,
            created_at=s.created_at,
            expires_at=s.expires_at,
            last_used_at=s.last_used_at,
            is_revoked=s.revoked_at is not None,
        )
        for s in rows
    ]


@router.post("/change-password", status_code=status.HTTP_200_OK)
def change_password(
    req: ChangePasswordRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change password for authenticated user and revoke all active sessions."""
    if not verify_password(req.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    current_user.password_hash = hash_password(req.new_password)
    AuthService.revoke_all_user_sessions(db, current_user.id)
    db.commit()
    _clear_auth_cookies(response)
    return {"message": "Password changed successfully. Please log in again."}


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
def forgot_password(req: PasswordResetRequest, db: Session = Depends(get_db)):
    """
    Initiate password reset with anti-enumeration response.
    Never exposes raw reset tokens in API responses and never simulates email delivery.
    """
    if not settings.email_provider_configured:
        return {
            "message": "If an account exists with this email, password reset instructions have been queued.",
            "email_delivery_status": "blocked_unconfigured",
        }
    raw_token = AuthService.create_password_reset_token(db, req.email)
    delivery_status = "sent"
    if raw_token:
        try:
            send_password_reset_email(req.email, raw_token)
        except EmailDeliveryError:
            delivery_status = "delivery_failed"
    return {
        "message": "If an account exists with this email, password reset instructions have been sent.",
        "email_delivery_status": delivery_status,
    }


@router.post("/reset-password", status_code=status.HTTP_200_OK)
def reset_password(req: PasswordResetConfirmRequest, db: Session = Depends(get_db)):
    """Confirm password reset with single-use token."""
    AuthService.reset_password_with_token(db, req.token, req.new_password)
    return {"message": "Password has been reset successfully. You may now log in."}


@router.post("/verify-email", status_code=status.HTTP_200_OK)
def verify_email(req: EmailVerifyRequest, db: Session = Depends(get_db)):
    """Verify user email address using a single-use verification token."""
    user = AuthService.verify_email_token(db, req.token)
    return {"message": "Email address verified successfully.", "email": user.email}


@router.post("/resend-verification", status_code=status.HTTP_200_OK)
def resend_verification(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Request a new email verification link (requires configured SMTP provider)."""
    if current_user.email_verified_at is not None:
        return {"message": "Email address is already verified."}
    if not settings.email_provider_configured:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Email delivery provider is not configured. Configure SMTP settings to enable verification emails.",
        )
    raw_token = AuthService.create_email_verification_token(db, current_user)
    try:
        send_verification_email(current_user.email, current_user.display_name, raw_token)
    except EmailDeliveryError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Failed to deliver verification email via SMTP: {exc}",
        )
    return {"message": "Verification instructions have been sent."}


# ==============================================================================
# TOTP Multi-Factor Authentication (MFA)
# ==============================================================================

@router.post("/mfa/setup", response_model=MFASetupResponse)
def mfa_setup(
    request: Request,
    req: Optional[MFASetupRequest] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Generate and stage a pending TOTP secret and otpauth:// URI.
    If MFA is already active, requires current_password and current_code;
    never disables active MFA until the new enrollment is verified.
    """
    client_ip = request.client.host if request.client else None
    request_id = getattr(request.state, "request_id", None)
    secret, uri = AuthService.setup_mfa(
        db,
        current_user,
        current_password=req.current_password if req else None,
        current_code=req.current_code if req else None,
        ip_address=client_ip,
        request_id=request_id,
    )
    return MFASetupResponse(secret=secret, otpauth_uri=uri)


@router.post("/mfa/enable", status_code=status.HTTP_200_OK)
def mfa_enable(
    req: MFAVerifyCodeRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Confirm pending authenticator enrollment with a live 6-digit TOTP code."""
    client_ip = request.client.host if request.client else None
    request_id = getattr(request.state, "request_id", None)
    current_sid = getattr(request.state, "session_id", None)
    AuthService.enable_mfa(
        db,
        current_user,
        req.code,
        current_session_id=current_sid,
        ip_address=client_ip,
        request_id=request_id,
    )
    return {"message": "MFA enabled successfully. Future logins will require a TOTP code."}


@router.post("/mfa/disable", status_code=status.HTTP_200_OK)
def mfa_disable(
    req: MFADisableRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Disable TOTP MFA (requires current password + live TOTP code)."""
    client_ip = request.client.host if request.client else None
    request_id = getattr(request.state, "request_id", None)
    current_sid = getattr(request.state, "session_id", None)
    AuthService.disable_mfa(
        db,
        current_user,
        req.current_password,
        req.code,
        current_session_id=current_sid,
        ip_address=client_ip,
        request_id=request_id,
    )
    return {"message": "MFA disabled successfully."}


@router.post("/mfa/verify", response_model=TokenResponse)
def mfa_verify_challenge(
    req: MFAChallengeVerifyRequest,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
):
    """Complete login for an MFA-enabled account by verifying the challenge token and TOTP code."""
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    token_resp = AuthService.verify_mfa_challenge(
        db,
        mfa_token=req.mfa_token,
        code=req.code,
        ip_address=client_ip,
        user_agent=user_agent,
    )
    _set_auth_cookies(response, token_resp.refresh_token)
    return token_resp
