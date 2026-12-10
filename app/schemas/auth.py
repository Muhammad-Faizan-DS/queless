"""Pydantic schemas for authentication, users, roles, and sessions."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, EmailStr, Field

PHONE_PATTERN = r"^\+?[0-9\-\s]{7,20}$"


class UserRegisterRequest(BaseModel):
    """Input schema for user registration."""

    email: EmailStr = Field(..., description="Unique user email address")
    full_name: str = Field(..., min_length=2, max_length=120, examples=["Ayesha Khan"])
    phone: Optional[str] = Field(
        default=None,
        pattern=PHONE_PATTERN,
        description="Contact phone number",
        examples=["+92-300-1234567"],
    )
    password: str = Field(..., min_length=8, max_length=72, description="Strong account password")
    role_name: Literal["customer", "business_owner"] = Field(
        default="customer",
        description="Public self-registration role (staff/managers are onboarded by business owners)",
    )


class UserLoginRequest(BaseModel):
    """Input schema for JSON login (alternative to OAuth2 form)."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=72)


class RefreshTokenRequest(BaseModel):
    """Input schema for refreshing an access token."""

    refresh_token: str = Field(..., min_length=20)


class RoleResponse(BaseModel):
    """Output schema for RBAC role."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    description: Optional[str] = None


class UserResponse(BaseModel):
    """Output schema for authenticated user details (excludes password hash)."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    email: EmailStr
    full_name: str
    phone: Optional[str] = None
    is_active: bool
    is_verified: bool
    role: RoleResponse
    created_at: datetime


class TokenResponse(BaseModel):
    """Output schema returned after successful authentication."""

    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in_minutes: int
    user: UserResponse
