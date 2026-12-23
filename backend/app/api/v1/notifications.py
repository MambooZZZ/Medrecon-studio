"""In-app notification endpoints (/notifications)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.governance import (
    MarkAllReadResponse,
    NotificationRead,
    UnreadCountRead,
)
from app.services.notification_service import (
    get_unread_count,
    list_notifications,
    mark_all_notifications_read,
    mark_notification_read,
)

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=PaginatedResponse[NotificationRead])
def list_notifications_endpoint(
    unread_only: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[NotificationRead]:
    rows, total = list_notifications(
        db,
        current_user=current_user,
        unread_only=unread_only,
        page=page,
        size=size,
    )
    return PaginatedResponse(
        items=[NotificationRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        size=size,
    )


@router.get("/unread-count", response_model=UnreadCountRead)
def unread_count_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UnreadCountRead:
    return UnreadCountRead(unread_count=get_unread_count(db, current_user=current_user))


@router.post("/{notification_id}/read", response_model=NotificationRead)
def mark_read_endpoint(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationRead:
    row = mark_notification_read(
        db, notification_id=notification_id, current_user=current_user
    )
    return NotificationRead.model_validate(row)


@router.post("/read-all", response_model=MarkAllReadResponse)
def mark_all_read_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MarkAllReadResponse:
    count = mark_all_notifications_read(db, current_user=current_user)
    return MarkAllReadResponse(marked_count=count)
