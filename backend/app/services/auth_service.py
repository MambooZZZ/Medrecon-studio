"""Authentication service."""

from __future__ import annotations

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import create_access_token, verify_password
from app.models.user import User
from app.schemas.auth import TokenResponse, UserRead
from app.services.audit_service import record_audit_log


def authenticate_user(
    db: Session,
    *,
    username: str,
    password: str,
    ip_address: str | None = None,
) -> TokenResponse:
    user = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if user is None or not verify_password(password, user.password_hash):
        record_audit_log(
            db,
            action="AUTH_LOGIN_FAILED",
            resource_type="user",
            resource_id=username,
            detail={"reason": "invalid_credentials"},
            ip_address=ip_address,
        )
        db.commit()
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="INVALID_CREDENTIALS",
            message="用户名或密码错误",
        )
    if not user.is_active:
        record_audit_log(
            db,
            action="AUTH_LOGIN_FAILED",
            resource_type="user",
            resource_id=str(user.id),
            detail={"reason": "inactive"},
            ip_address=ip_address,
        )
        db.commit()
        raise AppError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="USER_INACTIVE",
            message="账号已被停用，请联系管理员",
        )

    token, expires_in = create_access_token(user.id)
    record_audit_log(
        db,
        action="AUTH_LOGIN_SUCCEEDED",
        resource_type="user",
        user_id=user.id,
        resource_id=str(user.id),
        detail={"role": user.role},
        ip_address=ip_address,
    )
    db.commit()
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=UserRead.model_validate(user),
    )
