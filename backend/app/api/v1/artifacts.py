"""Authenticated artifact metadata, preview, and file download endpoints."""

from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, Request, status
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import get_current_user
from app.core.storage import StorageBackend, StorageError, get_storage
from app.models.artifact import Artifact
from app.models.user import User
from app.models.volume import Volume
from app.schemas.volume import ArtifactRead
from app.services.audit_service import (
    EXPORT_ACTION_BY_ARTIFACT_TYPE,
    record_audit_log,
)

router = APIRouter(prefix="/artifacts", tags=["artifacts"])


def _get_accessible_artifact(db: Session, artifact_id: uuid.UUID) -> Artifact:
    artifact = db.execute(
        select(Artifact)
        .join(Volume, Volume.id == Artifact.volume_id)
        .where(Artifact.id == artifact_id, Volume.deleted_at.is_(None))
    ).scalar_one_or_none()
    if artifact is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="ARTIFACT_NOT_FOUND",
            message="未找到指定的产物文件",
        )
    return artifact


def _resolve_existing_file(storage: StorageBackend, key: str | None) -> Path:
    if not key:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_NOT_AVAILABLE",
            message="该产物没有对应的预览或文件",
        )
    try:
        abs_path = storage.resolve_path(key)
    except StorageError as exc:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_STORAGE_KEY",
            message="产物存储路径非法",
        ) from exc
    if not abs_path.is_file():
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="FILE_MISSING",
            message="存储文件不存在",
        )
    return abs_path


@router.get("/{artifact_id}", response_model=ArtifactRead)
def get_artifact_endpoint(
    artifact_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ArtifactRead:
    artifact = _get_accessible_artifact(db, artifact_id)
    return ArtifactRead.model_validate(artifact)


@router.get("/{artifact_id}/preview")
def download_artifact_preview(
    artifact_id: uuid.UUID,
    _current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> FileResponse:
    artifact = _get_accessible_artifact(db, artifact_id)
    path = _resolve_existing_file(storage, artifact.preview_storage_key)
    return FileResponse(
        path=path,
        media_type="application/gzip",
        filename=path.name,
    )


@router.get("/{artifact_id}/file")
def download_artifact_file(
    artifact_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> FileResponse:
    artifact = _get_accessible_artifact(db, artifact_id)
    path = _resolve_existing_file(storage, artifact.storage_key)

    export_action = EXPORT_ACTION_BY_ARTIFACT_TYPE.get(artifact.artifact_type)
    if export_action is not None:
        record_audit_log(
            db,
            action=export_action,
            resource_type="artifact",
            user_id=current_user.id,
            resource_id=str(artifact.id),
            detail={"artifact_type": artifact.artifact_type, "output_port": artifact.output_port},
            ip_address=request.client.host if request.client else None,
        )
        db.commit()

    media_type = "application/octet-stream"
    if path.name.endswith(".nii.gz"):
        media_type = "application/gzip"
    elif path.name.endswith(".json"):
        media_type = "application/json"
    elif path.name.endswith(".html"):
        media_type = "text/html; charset=utf-8"
    elif path.name.endswith(".zip"):
        media_type = "application/zip"
    elif path.name.endswith(".png"):
        media_type = "image/png"

    return FileResponse(path=path, media_type=media_type, filename=path.name)
