"""ADMIN global audit log and export ledger query endpoint."""

from __future__ import annotations

import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_roles
from app.models.user import User
from app.schemas.admin import AuditLogRead
from app.schemas.common import PaginatedResponse
from app.services.audit_service import list_audit_logs

router = APIRouter(prefix="/audit-logs", tags=["audit-logs"])


@router.get("", response_model=PaginatedResponse[AuditLogRead])
def list_audit_logs_endpoint(
    action: str | None = Query(default=None),
    action_prefix: str | None = Query(default=None),
    user_id: uuid.UUID | None = Query(default=None),
    from_time: datetime | None = Query(default=None),
    to_time: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _current_user: User = Depends(require_roles("ADMIN")),
    db: Session = Depends(get_db),
) -> PaginatedResponse[AuditLogRead]:
    items, total = list_audit_logs(
        db,
        action=action,
        action_prefix=action_prefix,
        user_id=user_id,
        from_time=from_time,
        to_time=to_time,
        page=page,
        size=size,
    )
    return PaginatedResponse(items=items, total=total, page=page, size=size)
