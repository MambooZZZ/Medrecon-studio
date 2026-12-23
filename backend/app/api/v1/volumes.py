"""Volume CRUD and streaming upload endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.core.storage import StorageBackend, get_storage
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.governance import DeidApproveRequest, DeidRejectRequest
from app.schemas.volume import ArtifactRead, VolumeDetailRead, VolumeRead
from app.services.volume_service import (
    approve_volume_deid,
    bind_ground_truth_mask,
    create_volume_from_upload,
    get_volume_detail,
    list_volumes,
    reject_volume_deid,
    soft_delete_volume,
)

router = APIRouter(prefix="/volumes", tags=["volumes"])


@router.get("", response_model=PaginatedResponse[VolumeRead])
def list_volumes_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    volume_status: str | None = Query(default=None, alias="status"),
    priority: str | None = Query(default=None),
    q: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[VolumeRead]:
    ip = request.client.host if request.client else None
    items, total = list_volumes(
        db,
        page=page,
        size=size,
        current_user=current_user,
        project_id=project_id,
        volume_status=volume_status,
        priority=priority,
        q=q,
        ip_address=ip,
    )
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.post("", response_model=VolumeRead, status_code=status.HTTP_202_ACCEPTED)
async def upload_volume_endpoint(
    request: Request,
    file: UploadFile = File(...),
    project_id: uuid.UUID | None = Form(default=None),
    patient_id: uuid.UUID | None = Form(default=None),
    category_id: uuid.UUID | None = Form(default=None),
    anatomy_region: str | None = Form(default=None),
    clinical_purpose: str | None = Form(default=None),
    priority: str = Form(default="NORMAL"),
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> VolumeRead:
    ip = request.client.host if request.client else None
    return await create_volume_from_upload(
        db,
        storage,
        file=file,
        current_user=current_user,
        project_id=project_id,
        patient_id=patient_id,
        category_id=category_id,
        anatomy_region=anatomy_region,
        clinical_purpose=clinical_purpose,
        priority=priority,
        ip_address=ip,
    )


@router.get("/{volume_id}", response_model=VolumeDetailRead)
def get_volume_endpoint(
    volume_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VolumeDetailRead:
    ip = request.client.host if request.client else None
    return get_volume_detail(db, volume_id, current_user=current_user, ip_address=ip)


@router.post("/{volume_id}/ground-truth", response_model=ArtifactRead, status_code=status.HTTP_201_CREATED)
async def upload_ground_truth_endpoint(
    volume_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> ArtifactRead:
    ip = request.client.host if request.client else None
    return await bind_ground_truth_mask(
        db,
        storage,
        volume_id=volume_id,
        file=file,
        current_user=current_user,
        ip_address=ip,
    )


@router.post("/{volume_id}/approve-deid", response_model=VolumeDetailRead)
def approve_volume_deid_endpoint(
    volume_id: uuid.UUID,
    request: Request,
    payload: DeidApproveRequest | None = None,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> VolumeDetailRead:
    ip = request.client.host if request.client else None
    return approve_volume_deid(
        db,
        volume_id=volume_id,
        current_user=current_user,
        note=payload.note if payload is not None else None,
        ip_address=ip,
    )


@router.post("/{volume_id}/reject-deid", response_model=VolumeDetailRead)
def reject_volume_deid_endpoint(
    volume_id: uuid.UUID,
    payload: DeidRejectRequest,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> VolumeDetailRead:
    ip = request.client.host if request.client else None
    return reject_volume_deid(
        db,
        volume_id=volume_id,
        current_user=current_user,
        reason=payload.reason,
        ip_address=ip,
    )


@router.delete("/{volume_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_volume_endpoint(
    volume_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    soft_delete_volume(db, volume_id=volume_id, current_user=current_user, ip_address=ip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
