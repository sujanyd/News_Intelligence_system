"""
Pydantic v2 schemas for Authentication, MFA, Sessions, and Token Management.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRegisterRequest(BaseModel):
    """Payload for user self-registration."""
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128, description="Minimum 8 characters")
    display_name: str = Field(..., min_length=2, max_length=100)

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class UserLoginRequest(BaseModel):
    """Payload for user login (supports optional TOTP code for MFA-enabled accounts)."""
    email: EmailStr
    password: str = Field(..., min_length=1, max_length=128)
    mfa_code: Optional[str] = Field(None, min_length=6, max_length=10)

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class UserPublicResponse(BaseModel):
    """Public representation of a user profile. Never exposes password_hash or mfa_secret."""
    id: int
    email: str
    display_name: str
    role: str
    account_status: str
    is_verified: bool
    mfa_enabled: bool = False
    auth_provider: str = "local"
    avatar_url: Optional[str] = None
    created_at: datetime
    last_login_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class TokenResponse(BaseModel):
    """Standard token response with short-lived JWT access token and rotating refresh token."""
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    refresh_token: str
    user: UserPublicResponse


class RefreshTokenRequest(BaseModel):
    """Payload to refresh an access token (optional when HttpOnly cookie is used)."""
    refresh_token: Optional[str] = None


class PasswordResetRequest(BaseModel):
    """Payload to request a password reset email."""
    email: EmailStr


class PasswordResetConfirmRequest(BaseModel):
    """Payload to confirm password reset with a token."""
    token: str = Field(..., min_length=10)
    new_password: str = Field(..., min_length=8, max_length=128)


class EmailVerifyRequest(BaseModel):
    """Payload to verify an email address with a single-use token."""
    token: str = Field(..., min_length=10)


class ChangePasswordRequest(BaseModel):
    """Payload for an authenticated user to change their password."""
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=128)


class GoogleLoginRequest(BaseModel):
    """
    Strict payload containing ONLY a signed Google OAuth ID Token (JWT).
    Arbitrary unverified profile fields (email, google_id, display_name) are rejected.
    """
    credential: str = Field(..., min_length=20, description="Verified Google Identity Services ID Token (JWT)")

    model_config = ConfigDict(extra="forbid")


class GoogleLinkRequest(BaseModel):
    """Explicit account linking payload requiring current password + verified Google ID token."""
    credential: str = Field(..., min_length=20)
    current_password: str = Field(..., min_length=1)

    model_config = ConfigDict(extra="forbid")


class MFASetupRequest(BaseModel):
    """
    Optional payload for initiating TOTP MFA setup.
    When MFA is already active on the account, BOTH current_password and current_code
    are required to stage a replacement enrollment without disabling active MFA.
    """
    current_password: Optional[str] = Field(default=None, min_length=1)
    current_code: Optional[str] = Field(default=None, min_length=6, max_length=10)

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class MFASetupResponse(BaseModel):
    """Response when initiating TOTP MFA setup."""
    secret: str
    otpauth_uri: str
    expires_in_seconds: int = 900


class MFAVerifyCodeRequest(BaseModel):
    """Payload to enable MFA by verifying a live 6-digit TOTP code."""
    code: str = Field(..., min_length=6, max_length=10)

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class MFADisableRequest(BaseModel):
    """Payload to disable MFA (requires password + live TOTP code)."""
    current_password: str = Field(..., min_length=1)
    code: str = Field(..., min_length=6, max_length=10)

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class MFAChallengeVerifyRequest(BaseModel):
    """Payload to complete login after an MFA challenge."""
    mfa_token: str = Field(..., min_length=10)
    code: str = Field(..., min_length=6, max_length=10)

    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


class AuthConfigResponse(BaseModel):
    """Public authentication feature availability flags."""
    google_oauth_enabled: bool
    google_client_id: Optional[str] = None
    email_delivery_configured: bool


class UserSessionResponse(BaseModel):
    """Representation of an active user session."""
    id: int
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime
    is_revoked: bool = False

    model_config = ConfigDict(from_attributes=True)


# Rebuild schemas to resolve forward refs
TokenResponse.model_rebuild()
