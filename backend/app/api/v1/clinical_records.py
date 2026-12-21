"""Clinical records / reconstruction request & rule-engine reference plan endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.clinical import (
    ClinicalRecordCreate,
    ClinicalRecordDetailRead,
    ClinicalRecordRead,
    ClinicalRecordUpdate,
    GeneratePlanRequest,
)
from app.schemas.common import PaginatedResponse
from app.services.clinical_record_service import (
    create_clinical_record,
    generate_clinical_plan,
    get_clinical_record_detail,
    list_clinical_records,
    soft_delete_clinical_record,
    update_clinical_record,
)

router = APIRouter(prefix="/clinical-records", tags=["clinical-records"])


@router.get("", response_model=PaginatedResponse[ClinicalRecordRead])
def list_clinical_records_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    patient_id: uuid.UUID | None = Query(default=None),
    category_id: uuid.UUID | None = Query(default=None),
    record_status: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[ClinicalRecordRead]:
    ip = request.client.host if request.client else None
    items, total = list_clinical_records(
        db,
        current_user=current_user,
        project_id=project_id,
        patient_id=patient_id,
        category_id=category_id,
        record_status=record_status,
        priority=priority,
        q=q,
        page=page,
        size=size,
        ip_address=ip,
    )
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.post("", response_model=ClinicalRecordRead, status_code=status.HTTP_201_CREATED)
def create_clinical_record_endpoint(
    payload: ClinicalRecordCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClinicalRecordRead:
    ip = request.client.host if request.client else None
    return create_clinical_record(db, payload=payload, current_user=current_user, ip_address=ip)


@router.get("/{record_id}", response_model=ClinicalRecordDetailRead)
def get_clinical_record_endpoint(
    record_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClinicalRecordDetailRead:
    ip = request.client.host if request.client else None
    return get_clinical_record_detail(db, record_id=record_id, current_user=current_user, ip_address=ip)


@router.patch("/{record_id}", response_model=ClinicalRecordRead)
def update_clinical_record_endpoint(
    record_id: uuid.UUID,
    payload: ClinicalRecordUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClinicalRecordRead:
    ip = request.client.host if request.client else None
    return update_clinical_record(
        db,
        record_id=record_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )


@router.post("/{record_id}/generate-plan", response_model=ClinicalRecordRead)
def generate_clinical_plan_endpoint(
    record_id: uuid.UUID,
    payload: GeneratePlanRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ClinicalRecordRead:
    ip = request.client.host if request.client else None
    return generate_clinical_plan(
        db,
        record_id=record_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )


@router.delete("/{record_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_clinical_record_endpoint(
    record_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    soft_delete_clinical_record(db, record_id=record_id, current_user=current_user, ip_address=ip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
