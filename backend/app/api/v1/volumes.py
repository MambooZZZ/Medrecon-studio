"""Volume CRUD and streaming upload endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_user, require_roles
from app.core.storage import StorageBackend, get_storage
from app.models.user import User
from app.schemas.common import PaginatedResponse
from app.schemas.volume import ArtifactRead, VolumeDetailRead, VolumeRead
from app.services.volume_service import (
    bind_ground_truth_mask,
    create_volume_from_upload,
    get_volume_detail,
    list_volumes,
    soft_delete_volume,
)

router = APIRouter(prefix="/volumes", tags=["volumes"])


@router.get("", response_model=PaginatedResponse[VolumeRead])
def list_volumes_endpoint(
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[VolumeRead]:
    items, total = list_volumes(db, page=page, size=size)
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.post("", response_model=VolumeRead, status_code=status.HTTP_202_ACCEPTED)
async def upload_volume_endpoint(
    request: Request,
    file: UploadFile = File(...),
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
        ip_address=ip,
    )


@router.get("/{volume_id}", response_model=VolumeDetailRead)
def get_volume_endpoint(
    volume_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> VolumeDetailRead:
    return get_volume_detail(db, volume_id)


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
