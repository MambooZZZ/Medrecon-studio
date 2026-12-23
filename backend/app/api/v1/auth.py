"""Authentication endpoints (/auth/login, /auth/me)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.auth import LoginRequest, TokenResponse, UserRead
from app.schemas.governance import ChangePasswordRequest, SecurityActionResponse
from app.services.auth_service import (
    authenticate_user,
    change_own_password,
    logout_all_sessions,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    ip = request.client.host if request.client else None
    return authenticate_user(
        db,
        username=payload.username.strip(),
        password=payload.password,
        ip_address=ip,
    )


@router.get("/me", response_model=UserRead)
def me(current_user: User = Depends(get_current_user)) -> UserRead:
    return UserRead.model_validate(current_user)


@router.post("/change-password", response_model=SecurityActionResponse)
def change_password_endpoint(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SecurityActionResponse:
    ip = request.client.host if request.client else None
    return change_own_password(
        db,
        current_user=current_user,
        old_password=payload.old_password,
        new_password=payload.new_password,
        ip_address=ip,
    )


@router.post("/logout-all", response_model=SecurityActionResponse)
def logout_all_endpoint(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SecurityActionResponse:
    ip = request.client.host if request.client else None
    return logout_all_sessions(db, current_user=current_user, ip_address=ip)
