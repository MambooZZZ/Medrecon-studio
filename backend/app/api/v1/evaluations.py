"""3D mask/mesh quantitative evaluation comparison endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.evaluation import EvaluationCreate, EvaluationRead
from app.services.evaluation_service import (
    create_evaluation,
    get_evaluation_detail,
    list_evaluations,
)

router = APIRouter(prefix="/evaluations", tags=["evaluations"])


@router.post("", response_model=EvaluationRead, status_code=status.HTTP_202_ACCEPTED)
def create_evaluation_endpoint(
    payload: EvaluationCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> EvaluationRead:
    ip = request.client.host if request.client else None
    return create_evaluation(db, payload=payload, current_user=current_user, ip_address=ip)


@router.get("", response_model=PaginatedResponse[EvaluationRead])
def list_evaluations_endpoint(
    volume_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[EvaluationRead]:
    items, total = list_evaluations(db, volume_id=volume_id, page=page, size=size)
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.get("/{evaluation_id}", response_model=EvaluationRead)
def get_evaluation_endpoint(
    evaluation_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EvaluationRead:
    return get_evaluation_detail(db, evaluation_id)
