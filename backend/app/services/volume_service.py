"""Volume business logic: streaming quarantine write, anonymous code, soft delete."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime
from pathlib import Path

from fastapi import UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.core.storage import StorageBackend
from app.models.artifact import Artifact
from app.models.pipeline import PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.volume import ArtifactRead, VolumeDetailRead, VolumeRead
from app.services.audit_service import record_audit_log

logger = get_logger(__name__)

_ALLOWED_EXTENSIONS: dict[str, str] = {
    ".nrrd": "NRRD",
    ".nii.gz": "NIFTI",
    ".nii": "NIFTI",
}
_ACTIVE_RUN_STATES = ("QUEUED", "RUNNING", "CANCELLING")


def validate_upload_filename(filename: str | None) -> tuple[str, str]:
    """Return (safe_filename, source_format) or raise AppError."""
    raw_name = Path(filename or "").name.strip()
    lower = raw_name.lower()
    for ext, fmt in _ALLOWED_EXTENSIONS.items():
        if lower.endswith(ext):
            safe_name = f"upload{ext}"
            return safe_name, fmt
    raise AppError(
        status_code=status.HTTP_400_BAD_REQUEST,
        code="UNSUPPORTED_FORMAT",
        message="当前仅支持上传 .nrrd、.nii 或 .nii.gz 文件（DICOM Zip 将在后续版本开放）",
        detail={"filename": raw_name},
    )


def generate_volume_code(source_sha256: str, deid_salt: str, prefix: str = "CT") -> str:
    """Generate non-PHI anonymous volume code from HMAC prefix + short random suffix."""
    digest = hmac.new(
        deid_salt.encode("utf-8"),
        source_sha256.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()[:8].upper()
    suffix = secrets.token_hex(2).upper()
    return f"{prefix}-{digest}-{suffix}"


def _build_volume_read(volume: Volume, raw_artifact_id: uuid.UUID | None) -> VolumeRead:
    data = VolumeRead.model_validate(volume)
    return data.model_copy(update={"raw_artifact_id": raw_artifact_id})


def list_volumes(db: Session, *, page: int, size: int) -> tuple[list[VolumeRead], int]:
    total = db.execute(
        select(func.count(Volume.id)).where(Volume.deleted_at.is_(None))
    ).scalar_one()

    rows = (
        db.execute(
            select(Volume)
            .where(Volume.deleted_at.is_(None))
            .order_by(Volume.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    if not rows:
        return [], int(total)

    volume_ids = [v.id for v in rows]
    raw_artifacts = db.execute(
        select(Artifact.volume_id, Artifact.id).where(
            Artifact.volume_id.in_(volume_ids),
            Artifact.run_id.is_(None),
            Artifact.output_port == "raw",
        )
    ).all()
    raw_map = {vid: aid for vid, aid in raw_artifacts}
    return [_build_volume_read(v, raw_map.get(v.id)) for v in rows], int(total)


def get_volume_detail(db: Session, volume_id: uuid.UUID) -> VolumeDetailRead:
    volume = db.execute(
        select(Volume).where(Volume.id == volume_id, Volume.deleted_at.is_(None))
    ).scalar_one_or_none()
    if volume is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到指定的病例体数据",
        )

    artifacts = (
        db.execute(
            select(Artifact)
            .where(Artifact.volume_id == volume.id, Artifact.run_id.is_(None))
            .order_by(Artifact.created_at.asc())
        )
        .scalars()
        .all()
    )
    raw_artifact_id = next((a.id for a in artifacts if a.output_port == "raw"), None)
    base = _build_volume_read(volume, raw_artifact_id)
    return VolumeDetailRead(
        **base.model_dump(),
        artifacts=[ArtifactRead.model_validate(a) for a in artifacts],
    )


async def create_volume_from_upload(
    db: Session,
    storage: StorageBackend,
    *,
    file: UploadFile,
    current_user: User,
    dataset_source: str = "upload",
    ip_address: str | None = None,
) -> VolumeRead:
    settings = get_settings()
    safe_name, source_format = validate_upload_filename(file.filename)

    upload_id = uuid.uuid4().hex
    q_dir_key, q_dir_abs = storage.make_quarantine_dir(upload_id)
    q_file_key = f"{q_dir_key}/{safe_name}"
    q_file_abs = storage.resolve_path(q_file_key)

    hasher = hashlib.sha256()
    total_bytes = 0
    try:
        with q_file_abs.open("wb") as out_f:
            while True:
                chunk = await file.read(settings.upload_chunk_bytes)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > settings.max_upload_bytes:
                    raise AppError(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        code="VOLUME_TOO_LARGE",
                        message=f"上传文件超过大小限制（最大 {settings.max_upload_bytes // (1024 * 1024)} MB）",
                        detail={"max_bytes": settings.max_upload_bytes},
                    )
                hasher.update(chunk)
                out_f.write(chunk)
        if total_bytes == 0:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="EMPTY_FILE",
                message="上传文件为空",
            )
    except Exception:
        storage.remove_dir(q_dir_key)
        raise
    finally:
        await file.close()

    volume = Volume(
        id=uuid.uuid4(),
        code=generate_volume_code(hasher.hexdigest(), settings.deid_salt),
        modality="CT",
        source_format=source_format,
        dataset_source=dataset_source,
        status="INGESTING",
        created_by=current_user.id,
    )
    db.add(volume)
    record_audit_log(
        db,
        action="VOLUME_UPLOADED",
        resource_type="volume",
        user_id=current_user.id,
        resource_id=str(volume.id),
        detail={
            "code": volume.code,
            "source_format": source_format,
            "size_bytes": total_bytes,
            "dataset_source": dataset_source,
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(volume)

    # Dispatch after DB commit; if broker is unreachable, mark FAILED and clean quarantine.
    from app.workers.tasks_ingest import ingest_volume

    try:
        ingest_volume.apply_async(
            args=[str(volume.id), q_file_key, q_dir_key],
            queue="q_compute",
            task_id=f"ingest-{volume.id}",
        )
    except Exception as exc:
        logger.error("Failed to dispatch ingest task for volume %s: %s", volume.id, type(exc).__name__)
        volume.status = "FAILED"
        volume.error_message = "异步计算队列暂不可用，任务投递失败"
        db.commit()
        db.refresh(volume)
        storage.remove_dir(q_dir_key)

    return _build_volume_read(volume, None)


def soft_delete_volume(
    db: Session,
    *,
    volume_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> None:
    volume = db.execute(
        select(Volume).where(Volume.id == volume_id, Volume.deleted_at.is_(None)).with_for_update()
    ).scalar_one_or_none()
    if volume is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到指定的病例体数据",
        )

    if current_user.role != "ADMIN" and volume.created_by != current_user.id:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅管理员或病例创建者可删除该病例",
        )

    active_run_count = db.execute(
        select(func.count(PipelineRun.id)).where(
            PipelineRun.volume_id == volume.id,
            PipelineRun.deleted_at.is_(None),
            PipelineRun.status.in_(_ACTIVE_RUN_STATES),
        )
    ).scalar_one()
    if active_run_count > 0:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="VOLUME_HAS_ACTIVE_RUNS",
            message="该病例存在正在运行中的流水线任务，无法删除",
            detail={"active_runs": int(active_run_count)},
        )

    volume.deleted_at = datetime.now(UTC)
    record_audit_log(
        db,
        action="VOLUME_DELETED",
        resource_type="volume",
        user_id=current_user.id,
        resource_id=str(volume.id),
        detail={"code": volume.code},
        ip_address=ip_address,
    )
    db.commit()
