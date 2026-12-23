"""Authentication service."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.rate_limit import (
    clear_login_failures,
    is_login_rate_limited,
    record_login_failure,
)
from app.core.security import create_access_token, hash_password, verify_password
from app.models.user import User
from app.schemas.auth import TokenResponse, UserRead
from app.schemas.governance import SecurityActionResponse
from app.services.audit_service import record_audit_log


def authenticate_user(
    db: Session,
    *,
    username: str,
    password: str,
    ip_address: str | None = None,
) -> TokenResponse:
    limited, retry_after_s = is_login_rate_limited(ip_address, username)
    if limited:
        record_audit_log(
            db,
            action="AUTH_LOGIN_RATE_LIMITED",
            resource_type="user",
            resource_id=username,
            detail={"retry_after_s": retry_after_s},
            ip_address=ip_address,
        )
        db.commit()
        raise AppError(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="LOGIN_RATE_LIMITED",
            message="连续登录失败次数过多，请 5 分钟后再试",
            detail={"retry_after_s": retry_after_s},
        )

    user = db.execute(select(User).where(User.username == username)).scalar_one_or_none()
    if user is None or not verify_password(password, user.password_hash):
        attempts = record_login_failure(ip_address, username)
        record_audit_log(
            db,
            action="AUTH_LOGIN_FAILED",
            resource_type="user",
            resource_id=username,
            detail={"reason": "invalid_credentials", "attempts": attempts},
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

    clear_login_failures(ip_address, username)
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


def change_own_password(
    db: Session,
    *,
    current_user: User,
    old_password: str,
    new_password: str,
    ip_address: str | None = None,
) -> SecurityActionResponse:
    user = db.execute(
        select(User).where(User.id == current_user.id).with_for_update()
    ).scalar_one()
    if not verify_password(old_password, user.password_hash):
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_OLD_PASSWORD",
            message="原密码校验失败，请重新输入",
        )
    if new_password == old_password:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="PASSWORD_UNCHANGED",
            message="新密码不能与原密码相同",
        )
    user.password_hash = hash_password(new_password)
    user.token_valid_after = datetime.now(UTC)
    record_audit_log(
        db,
        action="AUTH_PASSWORD_CHANGED",
        resource_type="user",
        user_id=user.id,
        resource_id=str(user.id),
        detail={"username": user.username},
        ip_address=ip_address,
    )
    db.commit()
    return SecurityActionResponse(message="密码已更新，所有历史会话已失效，请使用新密码重新登录")


def logout_all_sessions(
    db: Session,
    *,
    current_user: User,
    ip_address: str | None = None,
) -> SecurityActionResponse:
    user = db.execute(
        select(User).where(User.id == current_user.id).with_for_update()
    ).scalar_one()
    user.token_valid_after = datetime.now(UTC)
    record_audit_log(
        db,
        action="AUTH_LOGOUT_ALL",
        resource_type="user",
        user_id=user.id,
        resource_id=str(user.id),
        detail={"username": user.username},
        ip_address=ip_address,
    )
    db.commit()
    return SecurityActionResponse(message="已退出所有设备，全部历史登录凭证已失效")
