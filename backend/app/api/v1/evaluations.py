"""3D mask/mesh quantitative evaluation comparison endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.evaluation import EvaluationCreate, EvaluationRead
from app.services.evaluation_service import (
    create_evaluation,
    export_evaluations_csv,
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
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    volume_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[EvaluationRead]:
    ip = request.client.host if request.client else None
    items, total = list_evaluations(
        db,
        volume_id=volume_id,
        project_id=project_id,
        current_user=current_user,
        page=page,
        size=size,
        ip_address=ip,
    )
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.get("/export.csv")
def export_evaluations_csv_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    volume_id: uuid.UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    csv_bytes, _ = export_evaluations_csv(
        db,
        current_user=current_user,
        project_id=project_id,
        volume_id=volume_id,
        ip_address=ip,
    )
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="medrecon_evaluations.csv"'},
    )


@router.get("/{evaluation_id}", response_model=EvaluationRead)
def get_evaluation_endpoint(
    evaluation_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> EvaluationRead:
    ip = request.client.host if request.client else None
    return get_evaluation_detail(db, evaluation_id, current_user=current_user, ip_address=ip)
