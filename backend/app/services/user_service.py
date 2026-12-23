"""Admin user management service (live-DB revocation and role updates)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.security import hash_password
from app.models.user import User
from app.schemas.admin import UserCreate, UserUpdate
from app.schemas.auth import UserRead
from app.schemas.governance import SecurityActionResponse
from app.services.audit_service import record_audit_log


def list_users(
    db: Session,
    *,
    q: str | None = None,
    role: str | None = None,
    is_active: bool | None = None,
    page: int = 1,
    size: int = 20,
) -> tuple[list[UserRead], int]:
    filters = []
    if q and q.strip():
        kw = f"%{q.strip()}%"
        filters.append(or_(User.username.ilike(kw), User.display_name.ilike(kw)))
    if role:
        filters.append(User.role == role)
    if is_active is not None:
        filters.append(User.is_active.is_(is_active))

    count_stmt = select(func.count(User.id))
    stmt = select(User)
    if filters:
        count_stmt = count_stmt.where(*filters)
        stmt = stmt.where(*filters)

    total = int(db.execute(count_stmt).scalar_one())
    rows = (
        db.execute(
            stmt.order_by(User.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return [UserRead.model_validate(u) for u in rows], total


def create_user(
    db: Session,
    *,
    payload: UserCreate,
    current_user: User,
    ip_address: str | None = None,
) -> UserRead:
    existing = db.execute(select(User).where(User.username == payload.username)).scalar_one_or_none()
    if existing is not None:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="USERNAME_EXISTS",
            message=f"用户名 '{payload.username}' 已存在",
        )

    user = User(
        id=uuid.uuid4(),
        username=payload.username,
        password_hash=hash_password(payload.password),
        role=payload.role,
        display_name=payload.display_name.strip() if payload.display_name else None,
        department=payload.department.strip() if payload.department else None,
        is_active=payload.is_active,
    )
    db.add(user)
    record_audit_log(
        db,
        action="USER_CREATED",
        resource_type="user",
        user_id=current_user.id,
        resource_id=str(user.id),
        detail={"username": user.username, "role": user.role, "is_active": user.is_active},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(user)
    return UserRead.model_validate(user)


def reset_user_password(
    db: Session,
    *,
    target_user_id: uuid.UUID,
    new_password: str,
    current_user: User,
    ip_address: str | None = None,
) -> SecurityActionResponse:
    user = db.execute(
        select(User).where(User.id == target_user_id).with_for_update()
    ).scalar_one_or_none()
    if user is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="未找到指定的用户账号",
        )
    user.password_hash = hash_password(new_password)
    user.token_valid_after = datetime.now(UTC)
    record_audit_log(
        db,
        action="USER_PASSWORD_RESET",
        resource_type="user",
        user_id=current_user.id,
        resource_id=str(user.id),
        detail={"username": user.username},
        ip_address=ip_address,
    )
    db.commit()
    return SecurityActionResponse(message=f"已重置用户 {user.username} 的密码并注销其历史会话")


def force_logout_user(
    db: Session,
    *,
    target_user_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> SecurityActionResponse:
    user = db.execute(
        select(User).where(User.id == target_user_id).with_for_update()
    ).scalar_one_or_none()
    if user is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="未找到指定的用户账号",
        )
    user.token_valid_after = datetime.now(UTC)
    record_audit_log(
        db,
        action="USER_FORCE_LOGOUT",
        resource_type="user",
        user_id=current_user.id,
        resource_id=str(user.id),
        detail={"username": user.username},
        ip_address=ip_address,
    )
    db.commit()
    return SecurityActionResponse(message=f"已强制用户 {user.username} 全部设备下线")


def update_user(
    db: Session,
    *,
    target_user_id: uuid.UUID,
    payload: UserUpdate,
    current_user: User,
    ip_address: str | None = None,
) -> UserRead:
    user = db.execute(select(User).where(User.id == target_user_id).with_for_update()).scalar_one_or_none()
    if user is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="未找到指定的用户账号",
        )

    if user.id == current_user.id:
        if payload.is_active is False:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="CANNOT_MODIFY_SELF_PRIVILEGE",
                message="不能停用当前登录的管理员自身账号",
            )
        if payload.role is not None and payload.role != "ADMIN":
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="CANNOT_MODIFY_SELF_PRIVILEGE",
                message="不能降级当前登录的管理员自身角色",
            )

    changes: dict[str, object] = {}
    if payload.role is not None and payload.role != user.role:
        changes["role"] = {"from": user.role, "to": payload.role}
        user.role = payload.role
    if payload.display_name is not None:
        val = payload.display_name.strip() or None
        if val != user.display_name:
            changes["display_name"] = {"from": user.display_name, "to": val}
            user.display_name = val
    if payload.department is not None:
        val = payload.department.strip() or None
        if val != user.department:
            changes["department"] = {"from": user.department, "to": val}
            user.department = val
    if payload.is_active is not None and payload.is_active != user.is_active:
        changes["is_active"] = {"from": user.is_active, "to": payload.is_active}
        user.is_active = payload.is_active

    if changes:
        action = "USER_DISABLED" if payload.is_active is False else "USER_UPDATED"
        record_audit_log(
            db,
            action=action,
            resource_type="user",
            user_id=current_user.id,
            resource_id=str(user.id),
            detail={"username": user.username, "changes": changes},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(user)

    return UserRead.model_validate(user)


def reset_user_password(
    db: Session,
    *,
    target_user_id: uuid.UUID,
    new_password: str,
    current_user: User,
    ip_address: str | None = None,
) -> SecurityActionResponse:
    user = db.execute(
        select(User).where(User.id == target_user_id).with_for_update()
    ).scalar_one_or_none()
    if user is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="未找到指定的用户账号",
        )
    user.password_hash = hash_password(new_password)
    user.token_valid_after = datetime.now(UTC)
    record_audit_log(
        db,
        action="USER_PASSWORD_RESET",
        resource_type="user",
        user_id=current_user.id,
        resource_id=str(user.id),
        detail={"username": user.username},
        ip_address=ip_address,
    )
    db.commit()
    return SecurityActionResponse(message=f"已重置用户 {user.username} 的密码并注销其历史会话")


def force_logout_user(
    db: Session,
    *,
    target_user_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> SecurityActionResponse:
    user = db.execute(
        select(User).where(User.id == target_user_id).with_for_update()
    ).scalar_one_or_none()
    if user is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="未找到指定的用户账号",
        )
    user.token_valid_after = datetime.now(UTC)
    record_audit_log(
        db,
        action="USER_FORCE_LOGOUT",
        resource_type="user",
        user_id=current_user.id,
        resource_id=str(user.id),
        detail={"username": user.username},
        ip_address=ip_address,
    )
    db.commit()
    return SecurityActionResponse(message=f"已强制用户 {user.username} 全部设备下线")
