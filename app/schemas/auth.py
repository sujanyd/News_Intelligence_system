"""
Pydantic v2 schemas for Authentication and Token Management.
"""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserRegisterRequest(BaseModel):
    """Payload for user self-registration."""
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=128, description="Minimum 8 characters")
    display_name: str = Field(..., min_length=2, max_length=100)

    model_config = ConfigDict(str_strip_whitespace=True)


class UserLoginRequest(BaseModel):
    """Payload for user login."""
    email: EmailStr
    password: str = Field(..., min_length=1)

    model_config = ConfigDict(str_strip_whitespace=True)


class UserPublicResponse(BaseModel):
    """Public representation of a user profile."""
    id: int
    email: str
    display_name: str
    role: str
    account_status: str
    is_verified: bool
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
    """Payload to refresh an access token."""
    refresh_token: str


class PasswordResetRequest(BaseModel):
    """Payload to request a password reset email."""
    email: EmailStr


class PasswordResetConfirmRequest(BaseModel):
    """Payload to confirm password reset with a token."""
    token: str
    new_password: str = Field(..., min_length=8, max_length=128)


class ChangePasswordRequest(BaseModel):
    """Payload for an authenticated user to change their password."""
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=128)


class GoogleLoginRequest(BaseModel):
    """Payload containing Google ID token from frontend sign-in or authorization code."""
    credential: Optional[str] = Field(None, description="Google OAuth ID Token (JWT)")
    email: Optional[EmailStr] = None
    display_name: Optional[str] = None
    google_id: Optional[str] = None
    avatar_url: Optional[str] = None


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
