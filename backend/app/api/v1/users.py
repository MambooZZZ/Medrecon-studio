"""ADMIN user management endpoints (live role and active-state updates)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_roles
from app.models.user import User
from app.schemas.admin import UserCreate, UserUpdate
from app.schemas.auth import UserRead
from app.schemas.common import PaginatedResponse
from app.schemas.governance import AdminResetPasswordRequest, SecurityActionResponse
from app.services.user_service import (
    create_user,
    force_logout_user,
    list_users,
    reset_user_password,
    update_user,
)

router = APIRouter(prefix="/users", tags=["users"])


@router.get("", response_model=PaginatedResponse[UserRead])
def list_users_endpoint(
    q: str | None = Query(default=None),
    role: str | None = Query(default=None),
    is_active: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> PaginatedResponse[UserRead]:
    items, total = list_users(db, q=q, role=role, is_active=is_active, page=page, size=size)
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user_endpoint(
    payload: UserCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> UserRead:
    ip = request.client.host if request.client else None
    return create_user(db, payload=payload, current_user=current_user, ip_address=ip)


@router.patch("/{user_id}", response_model=UserRead)
def update_user_endpoint(
    user_id: uuid.UUID,
    payload: UserUpdate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> UserRead:
    ip = request.client.host if request.client else None
    return update_user(
        db,
        target_user_id=user_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )


@router.post("/{user_id}/reset-password", response_model=SecurityActionResponse)
def reset_user_password_endpoint(
    user_id: uuid.UUID,
    payload: AdminResetPasswordRequest,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> SecurityActionResponse:
    ip = request.client.host if request.client else None
    return reset_user_password(
        db,
        target_user_id=user_id,
        new_password=payload.new_password,
        current_user=current_user,
        ip_address=ip,
    )


@router.post("/{user_id}/force-logout", response_model=SecurityActionResponse)
def force_logout_user_endpoint(
    user_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> SecurityActionResponse:
    ip = request.client.host if request.client else None
    return force_logout_user(
        db,
        target_user_id=user_id,
        current_user=current_user,
        ip_address=ip,
    )
