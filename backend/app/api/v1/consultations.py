"""Slimmed Positioning A consultation message endpoints (/consultations/messages)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.governance import (
    ConsultationMessageCreate,
    ConsultationMessageListRead,
    ConsultationMessageRead,
    ConsultationScopeType,
)
from app.services.consultation_service import (
    create_consultation_message,
    list_consultation_messages,
)

router = APIRouter(prefix="/consultations", tags=["consultations"])


@router.get("/messages", response_model=ConsultationMessageListRead)
def list_consultation_messages_endpoint(
    request: Request,
    scope_type: ConsultationScopeType = Query(...),
    scope_id: uuid.UUID = Query(...),
    after_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConsultationMessageListRead:
    ip = request.client.host if request.client else None
    items, total = list_consultation_messages(
        db,
        scope_type=scope_type,
        scope_id=scope_id,
        current_user=current_user,
        after_id=after_id,
        limit=limit,
        ip_address=ip,
    )
    return ConsultationMessageListRead(items=items, total=total)


@router.post("/messages", response_model=ConsultationMessageRead, status_code=status.HTTP_201_CREATED)
def create_consultation_message_endpoint(
    payload: ConsultationMessageCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ConsultationMessageRead:
    ip = request.client.host if request.client else None
    return create_consultation_message(
        db,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )
