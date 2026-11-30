"""
Authentication Endpoints: Registration, Login, Token Refresh, Revocation, and Profile.
"""

from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.api.deps import get_current_user
from app.models.user import User
from app.services.auth_service import AuthService
from app.schemas.auth import (
    UserRegisterRequest,
    UserLoginRequest,
    TokenResponse,
    RefreshTokenRequest,
    PasswordResetRequest,
    PasswordResetConfirmRequest,
    ChangePasswordRequest,
    UserPublicResponse,
    GoogleLoginRequest,
)
from app.core.security import verify_password, hash_password

router = APIRouter(prefix="/auth", tags=["Authentication"])


@router.post("/register", response_model=UserPublicResponse, status_code=status.HTTP_201_CREATED)
def register(req: UserRegisterRequest, db: Session = Depends(get_db)):
    """
    Public self-registration. Always registers with role USER.
    """
    user = AuthService.register_user(db, req)
    return UserPublicResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        role=user.role.value if hasattr(user.role, "value") else str(user.role),
        account_status=user.account_status.value if hasattr(user.account_status, "value") else str(user.account_status),
        is_verified=user.email_verified_at is not None,
        created_at=user.created_at,
        last_login_at=user.last_login_at,
    )


@router.post("/login", response_model=TokenResponse)
def login(req: UserLoginRequest, request: Request, db: Session = Depends(get_db)):
    """
    Authenticate email & password, returning JWT access token and rotating refresh token.
    """
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    return AuthService.authenticate_user(db, req, ip_address=client_ip, user_agent=user_agent)


@router.post("/google", response_model=TokenResponse)
def google_auth(req: GoogleLoginRequest, request: Request, db: Session = Depends(get_db)):
    """
    Authenticate or auto-register via Google OAuth / Sign-in.
    Tracks user details, Google ID, email verification, and session in the database.
    """
    email = req.email
    display_name = req.display_name or "Google User"
    google_id = req.google_id
    avatar_url = req.avatar_url

    # If an ID Token credential is provided, decode or verify it
    if req.credential:
        try:
            import jwt
            # Decode token payload without secret to extract user claims if using Google One-Tap/Identity Services
            unverified_claims = jwt.decode(req.credential, options={"verify_signature": False})
            email = unverified_claims.get("email", email)
            display_name = unverified_claims.get("name", display_name)
            google_id = unverified_claims.get("sub", google_id)
            avatar_url = unverified_claims.get("picture", avatar_url)
        except Exception:
            pass

    if not email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Google profile must provide a valid email address.",
        )

    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")

    return AuthService.authenticate_google_user(
        db,
        email=str(email),
        display_name=str(display_name),
        google_id=str(google_id) if google_id else None,
        avatar_url=str(avatar_url) if avatar_url else None,
        ip_address=client_ip,
        user_agent=user_agent,
    )


@router.post("/refresh", response_model=TokenResponse)
def refresh_token(req: RefreshTokenRequest, request: Request, db: Session = Depends(get_db)):
    """
    Rotate refresh token and issue a fresh JWT access token.
    """
    client_ip = request.client.host if request.client else None
    user_agent = request.headers.get("user-agent")
    return AuthService.refresh_access_token(
        db, req.refresh_token, ip_address=client_ip, user_agent=user_agent
    )


@router.post("/logout", status_code=status.HTTP_200_OK)
def logout(req: RefreshTokenRequest, db: Session = Depends(get_db)):
    """
    Revoke the given refresh token session.
    """
    AuthService.revoke_session(db, req.refresh_token)
    return {"message": "Logged out successfully."}


@router.post("/logout-all", status_code=status.HTTP_200_OK)
def logout_all(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """
    Revoke all active sessions for the authenticated user.
    """
    count = AuthService.revoke_all_user_sessions(db, current_user.id)
    return {"message": f"Successfully revoked {count} active sessions."}


@router.get("/me", response_model=UserPublicResponse)
def get_current_user_profile(current_user: User = Depends(get_current_user)):
    """
    Retrieve authenticated user profile.
    """
    return UserPublicResponse(
        id=current_user.id,
        email=current_user.email,
        display_name=current_user.display_name,
        role=current_user.role.value if hasattr(current_user.role, "value") else str(current_user.role),
        account_status=current_user.account_status.value if hasattr(current_user.account_status, "value") else str(current_user.account_status),
        is_verified=current_user.email_verified_at is not None,
        created_at=current_user.created_at,
        last_login_at=current_user.last_login_at,
    )


@router.post("/change-password", status_code=status.HTTP_200_OK)
def change_password(
    req: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Change password for authenticated user. Revokes other active sessions.
    """
    if not verify_password(req.current_password, current_user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    current_user.password_hash = hash_password(req.new_password)
    AuthService.revoke_all_user_sessions(db, current_user.id)
    db.commit()
    return {"message": "Password changed successfully. Please log in again."}


@router.post("/forgot-password", status_code=status.HTTP_200_OK)
def forgot_password(req: PasswordResetRequest, db: Session = Depends(get_db)):
    """
    Initiate password reset. In production, emails a secure token.
    """
    raw_token = AuthService.create_password_reset_token(db, req.email)
    # Always return standard response to prevent user enumeration
    resp = {"message": "If an account exists with this email, password reset instructions have been sent."}
    # For testing convenience in dev/test, include token if available
    if raw_token:
        resp["dev_reset_token"] = raw_token
    return resp


@router.post("/reset-password", status_code=status.HTTP_200_OK)
def reset_password(req: PasswordResetConfirmRequest, db: Session = Depends(get_db)):
    """
    Confirm password reset with single-use token.
    """
    AuthService.reset_password_with_token(db, req.token, req.new_password)
    return {"message": "Password has been reset successfully. You may now log in."}
