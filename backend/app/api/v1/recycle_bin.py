"""Recycle bin endpoints (/recycle-bin)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import require_roles
from app.models.user import User
from app.schemas.governance import (
    RecycleBinListRead,
    RecycleBinRestoreResponse,
    RecycleResourceType,
)
from app.services.recycle_bin_service import list_recycle_bin, restore_recycle_bin_item

router = APIRouter(prefix="/recycle-bin", tags=["recycle-bin"])


@router.get("", response_model=RecycleBinListRead)
def list_recycle_bin_endpoint(
    resource_type: RecycleResourceType | None = Query(default=None),
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> RecycleBinListRead:
    items = list_recycle_bin(db, current_user=current_user, resource_type=resource_type)
    return RecycleBinListRead(items=items, total=len(items))


@router.post("/{resource_type}/{resource_id}/restore", response_model=RecycleBinRestoreResponse)
def restore_recycle_bin_endpoint(
    resource_type: RecycleResourceType,
    resource_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> RecycleBinRestoreResponse:
    ip = request.client.host if request.client else None
    return restore_recycle_bin_item(
        db,
        resource_type=resource_type,
        resource_id=resource_id,
        current_user=current_user,
        ip_address=ip,
    )
