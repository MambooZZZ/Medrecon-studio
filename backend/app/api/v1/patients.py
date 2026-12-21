"""De-identified patient archive endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user
from app.models.user import User
from app.schemas.clinical import (
    ClinicalRecordRead,
    PatientCreate,
    PatientDetailRead,
    PatientRead,
    PatientUpdate,
)
from app.schemas.common import PaginatedResponse
from app.schemas.volume import VolumeRead
from app.services.clinical_record_service import _enrich_records
from app.services.patient_service import (
    create_patient,
    get_patient_detail,
    list_patients,
    soft_delete_patient,
    update_patient,
)

router = APIRouter(prefix="/patients", tags=["patients"])


@router.get("", response_model=PaginatedResponse[PatientRead])
def list_patients_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    care_status: str | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[PatientRead]:
    ip = request.client.host if request.client else None
    items, total = list_patients(
        db,
        current_user=current_user,
        project_id=project_id,
        care_status=care_status,
        q=q,
        page=page,
        size=size,
        ip_address=ip,
    )
    return PaginatedResponse(
        items=[PatientRead.model_validate(i) for i in items],
        total=total,
        page=page,
        size=size,
    )


@router.post("", response_model=PatientRead, status_code=status.HTTP_201_CREATED)
def create_patient_endpoint(
    payload: PatientCreate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PatientRead:
    ip = request.client.host if request.client else None
    item = create_patient(db, payload=payload, current_user=current_user, ip_address=ip)
    return PatientRead.model_validate(item)


@router.get("/{patient_id}", response_model=PatientDetailRead)
def get_patient_endpoint(
    patient_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PatientDetailRead:
    ip = request.client.host if request.client else None
    base_dict, volumes, records = get_patient_detail(
        db,
        patient_id=patient_id,
        current_user=current_user,
        ip_address=ip,
    )
    return PatientDetailRead(
        **base_dict,
        volumes=[VolumeRead.model_validate(v) for v in volumes],
        clinical_records=_enrich_records(db, records),
    )


@router.patch("/{patient_id}", response_model=PatientRead)
def update_patient_endpoint(
    patient_id: uuid.UUID,
    payload: PatientUpdate,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PatientRead:
    ip = request.client.host if request.client else None
    item = update_patient(
        db,
        patient_id=patient_id,
        payload=payload,
        current_user=current_user,
        ip_address=ip,
    )
    return PatientRead.model_validate(item)


@router.delete("/{patient_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_patient_endpoint(
    patient_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    soft_delete_patient(db, patient_id=patient_id, current_user=current_user, ip_address=ip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
