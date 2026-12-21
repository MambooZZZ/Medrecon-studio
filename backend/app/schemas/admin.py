"""Pydantic schemas for ADMIN user management and global audit logs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.auth import UserRole


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[a-zA-Z0-9._-]+$")
    password: str = Field(min_length=8, max_length=256)
    role: UserRole = "RESEARCHER"
    display_name: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=64)
    is_active: bool = True


class UserUpdate(BaseModel):
    role: UserRole | None = None
    display_name: str | None = Field(default=None, max_length=64)
    department: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: uuid.UUID | None
    username: str | None = None
    action: str
    resource_type: str
    resource_id: str | None
    detail: dict[str, Any] | None
    ip_address: str | None
    created_at: datetime
