"""Pipeline run triggering, polling detail, listing, and soft delete endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.pipeline import RunCreate, RunDetailRead, RunRead
from app.services.run_service import create_run, get_run_detail, list_runs, soft_delete_run

router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("", response_model=RunRead, status_code=status.HTTP_202_ACCEPTED)
def create_run_endpoint(
    payload: RunCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> RunRead:
    ip = request.client.host if request.client else None
    return create_run(db, payload=payload, current_user=current_user, ip_address=ip)


@router.get("", response_model=PaginatedResponse[RunRead])
def list_runs_endpoint(
    volume_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[RunRead]:
    items, total = list_runs(db, volume_id=volume_id, page=page, size=size)
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.get("/{run_id}", response_model=RunDetailRead)
def get_run_endpoint(
    run_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RunDetailRead:
    return get_run_detail(db, run_id, reconcile=True)


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run_endpoint(
    run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    soft_delete_run(db, run_id=run_id, current_user=current_user, ip_address=ip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
