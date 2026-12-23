"""Batch reconstruction endpoints (/batches)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.governance import (
    BatchCreate,
    BatchDetailRead,
    BatchRead,
    BatchRerunFailedResponse,
)
from app.services.batch_service import (
    create_batch,
    get_batch_detail,
    list_batches,
    rerun_failed_in_batch,
)

router = APIRouter(prefix="/batches", tags=["batches"])


@router.get("", response_model=PaginatedResponse[BatchRead])
def list_batches_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[BatchRead]:
    ip = request.client.host if request.client else None
    items, total = list_batches(
        db,
        current_user=current_user,
        project_id=project_id,
        page=page,
        size=size,
        ip_address=ip,
    )
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.post("", response_model=BatchDetailRead, status_code=status.HTTP_202_ACCEPTED)
def create_batch_endpoint(
    payload: BatchCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> BatchDetailRead:
    ip = request.client.host if request.client else None
    return create_batch(db, payload=payload, current_user=current_user, ip_address=ip)


@router.get("/{batch_id}", response_model=BatchDetailRead)
def get_batch_endpoint(
    batch_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BatchDetailRead:
    ip = request.client.host if request.client else None
    return get_batch_detail(
        db, batch_id=batch_id, current_user=current_user, ip_address=ip
    )


@router.post("/{batch_id}/rerun-failed", response_model=BatchRerunFailedResponse, status_code=status.HTTP_202_ACCEPTED)
def rerun_failed_batch_endpoint(
    batch_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> BatchRerunFailedResponse:
    ip = request.client.host if request.client else None
    return rerun_failed_in_batch(
        db, batch_id=batch_id, current_user=current_user, ip_address=ip
    )
