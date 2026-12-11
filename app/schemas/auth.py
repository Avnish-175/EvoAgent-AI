"""Pydantic schemas for multi-user authentication, profile, and RBAC management."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field


class UserRegisterRequest(BaseModel):
    """Public user registration request (role is always assigned as 'user')."""

    email: str = Field(..., min_length=5, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    username: str = Field(..., min_length=3, max_length=64, pattern=r"^[a-zA-Z0-9_\-]+$")
    password: str = Field(..., min_length=8, max_length=128)


class UserLoginRequest(BaseModel):
    """Login request accepting username or email."""

    username_or_email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=128)


class PasswordChangeRequest(BaseModel):
    """Authenticated user password change request."""

    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


class UserRoleUpdateRequest(BaseModel):
    """Admin-only role update request."""

    role: Literal["user", "operator", "admin"]


class UserStatusUpdateRequest(BaseModel):
    """Admin-only account activation/deactivation request."""

    is_active: bool


class UserResponse(BaseModel):
    """Public user profile (never exposes password_hash)."""

    id: str
    email: str
    username: str
    role: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AuthTokenResponse(BaseModel):
    """Response returned upon successful login or registration."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserResponse
