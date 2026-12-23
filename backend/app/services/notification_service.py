"""In-app PostgreSQL notifications service (30s polling bell, no Redis state keys)."""

from __future__ import annotations

import uuid
from collections.abc import Iterable

from fastapi import status
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.governance import Notification
from app.models.user import User


def create_notification(
    db: Session,
    *,
    user_id: uuid.UUID,
    ntype: str,
    title: str,
    content: str,
    link_path: str | None = None,
) -> Notification:
    """Append a notification row within the caller's transaction (caller commits)."""
    row = Notification(
        user_id=user_id,
        type=ntype,
        title=title[:160],
        content=content,
        link_path=link_path[:255] if link_path else None,
        is_read=False,
    )
    db.add(row)
    return row


def notify_users(
    db: Session,
    *,
    user_ids: Iterable[uuid.UUID | None],
    ntype: str,
    title: str,
    content: str,
    link_path: str | None = None,
    exclude_user_id: uuid.UUID | None = None,
) -> int:
    """Create notifications for a deduplicated set of active user IDs (within caller tx)."""
    unique_ids = [
        uid
        for uid in dict.fromkeys(u for u in user_ids if u is not None)
        if uid != exclude_user_id
    ]
    if not unique_ids:
        return 0
    active_ids = set(
        db.execute(
            select(User.id).where(User.id.in_(unique_ids), User.is_active.is_(True))
        )
        .scalars()
        .all()
    )
    count = 0
    for uid in unique_ids:
        if uid in active_ids:
            create_notification(
                db,
                user_id=uid,
                ntype=ntype,
                title=title,
                content=content,
                link_path=link_path,
            )
            count += 1
    return count


def list_notifications(
    db: Session,
    *,
    current_user: User,
    unread_only: bool = False,
    page: int = 1,
    size: int = 20,
) -> tuple[list[Notification], int]:
    filters = [Notification.user_id == current_user.id]
    if unread_only:
        filters.append(Notification.is_read.is_(False))
    total = int(db.execute(select(func.count(Notification.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(Notification)
            .where(*filters)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return rows, total


def get_unread_count(db: Session, *, current_user: User) -> int:
    return int(
        db.execute(
            select(func.count(Notification.id)).where(
                Notification.user_id == current_user.id,
                Notification.is_read.is_(False),
            )
        ).scalar_one()
    )


def mark_notification_read(
    db: Session,
    *,
    notification_id: int,
    current_user: User,
) -> Notification:
    row = db.execute(
        select(Notification)
        .where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="NOTIFICATION_NOT_FOUND",
            message="未找到指定的站内通知",
        )
    if not row.is_read:
        row.is_read = True
        db.commit()
        db.refresh(row)
    return row


def mark_all_notifications_read(db: Session, *, current_user: User) -> int:
    result = db.execute(
        update(Notification)
        .where(Notification.user_id == current_user.id, Notification.is_read.is_(False))
        .values(is_read=True)
    )
    db.commit()
    return int(result.rowcount or 0)
