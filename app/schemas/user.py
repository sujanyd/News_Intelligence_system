"""
Pydantic v2 schemas for User Profiles, Preferences, and Management.
"""

from datetime import datetime
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, EmailStr, Field


class UserProfileUpdate(BaseModel):
    """Payload to update the current user's profile."""
    display_name: Optional[str] = Field(None, min_length=2, max_length=100)

    model_config = ConfigDict(str_strip_whitespace=True)


class UserPreferencesResponse(BaseModel):
    """User preferences response model."""
    id: int
    user_id: int
    theme: str
    preferred_language: str
    timezone: str
    personalization_enabled: bool
    email_notifications: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UserPreferencesUpdate(BaseModel):
    """Payload to update user preferences."""
    theme: Optional[str] = None
    preferred_language: Optional[str] = None
    timezone: Optional[str] = None
    personalization_enabled: Optional[bool] = None
    email_notifications: Optional[bool] = None

    model_config = ConfigDict(str_strip_whitespace=True)


class UserAdminResponse(BaseModel):
    """Administrative representation of a user."""
    id: int
    email: str
    display_name: str
    role: str
    account_status: str
    is_verified: bool
    auth_provider: str = "local"
    avatar_url: Optional[str] = None
    mfa_enabled: bool
    created_at: datetime
    updated_at: datetime
    last_login_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class UserAdminUpdate(BaseModel):
    """Payload for administrator to update a user's role or status."""
    role: Optional[str] = None
    account_status: Optional[str] = None
    display_name: Optional[str] = None

    model_config = ConfigDict(str_strip_whitespace=True)
