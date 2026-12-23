"""Volume business logic: streaming quarantine write, anonymous code, soft delete."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

import nibabel as nib
import numpy as np
from fastapi import UploadFile, status
from medrecon_engine.core.exceptions import EmptyMaskError, EngineError
from medrecon_engine.core.io import compute_sha256, save_nifti_deterministic, to_uint8_mask
from medrecon_engine.core.metrics import compute_artifact_metrics
from medrecon_engine.core.preview import compute_preview_grid, generate_preview_nifti
from medrecon_engine.core.types import ArtifactType
from medrecon_engine.deid import load_nifti_as_ras, load_nrrd_as_ras
from medrecon_engine.evaluation import compute_mask_bbox_ras
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import AppError
from app.core.logging import get_logger
from app.core.storage import StorageBackend
from app.models.artifact import Artifact
from app.models.evaluation import EvaluationComparison
from app.models.pipeline import PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.volume import ArtifactRead, VolumeDetailRead, VolumeRead
from app.services.audit_service import record_audit_log
from app.services.project_service import (
    ensure_project_access,
    get_or_create_default_project,
    visible_project_condition,
)

logger = get_logger(__name__)

_ALLOWED_EXTENSIONS: dict[str, str] = {
    ".nrrd": "NRRD",
    ".nii.gz": "NIFTI",
    ".nii": "NIFTI",
    ".zip": "DICOM",
}
_ALLOWED_GT_EXTENSIONS: dict[str, str] = {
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
        message="仅支持上传 .nrrd、.nii、.nii.gz 或 DICOM .zip 文件",
        detail={"filename": raw_name},
    )


def _validate_gt_filename(filename: str | None) -> tuple[str, str]:
    raw_name = Path(filename or "").name.strip()
    lower = raw_name.lower()
    for ext, fmt in _ALLOWED_GT_EXTENSIONS.items():
        if lower.endswith(ext):
            return f"gt{ext}", fmt
    raise AppError(
        status_code=status.HTTP_400_BAD_REQUEST,
        code="UNSUPPORTED_FORMAT",
        message="参考掩码（GT）仅支持 .nrrd、.nii 或 .nii.gz 格式",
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


def _build_volume_read(
    volume: Volume,
    raw_artifact_id: uuid.UUID | None,
    gt_artifact_id: uuid.UUID | None = None,
    deid_dicom_artifact_id: uuid.UUID | None = None,
) -> VolumeRead:
    data = VolumeRead.model_validate(volume)
    return data.model_copy(
        update={
            "raw_artifact_id": raw_artifact_id,
            "gt_artifact_id": gt_artifact_id,
            "deid_dicom_artifact_id": deid_dicom_artifact_id,
        }
    )


def list_volumes(
    db: Session,
    *,
    page: int,
    size: int,
    current_user: User | None = None,
    project_id: uuid.UUID | None = None,
    volume_status: str | None = None,
    priority: str | None = None,
    q: str | None = None,
    ip_address: str | None = None,
) -> tuple[list[VolumeRead], int]:
    filters = [Volume.deleted_at.is_(None)]
    if project_id is not None:
        if current_user is not None:
            ensure_project_access(
                db,
                current_user,
                project_id,
                ip_address=ip_address,
                resource_type="volume_list",
                resource_id=project_id,
            )
        filters.append(Volume.project_id == project_id)
    elif current_user is not None:
        vis = visible_project_condition(current_user, Volume.project_id)
        if vis is not None:
            filters.append(vis)

    if volume_status:
        filters.append(Volume.status == volume_status)
    if priority:
        filters.append(Volume.priority == priority)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        filters.append(
            or_(
                Volume.code.ilike(kw),
                Volume.anatomy_region.ilike(kw),
                Volume.clinical_purpose.ilike(kw),
            )
        )

    total = db.execute(select(func.count(Volume.id)).where(*filters)).scalar_one()

    rows = (
        db.execute(
            select(Volume)
            .where(*filters)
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
    ingest_artifacts = db.execute(
        select(Artifact.volume_id, Artifact.output_port, Artifact.id).where(
            Artifact.volume_id.in_(volume_ids),
            Artifact.run_id.is_(None),
            Artifact.output_port.in_(("raw", "gt", "deid_dicom")),
        )
    ).all()
    port_map: dict[tuple[uuid.UUID, str], uuid.UUID] = {
        (vid, port): aid for vid, port, aid in ingest_artifacts
    }
    return [
        _build_volume_read(
            v,
            port_map.get((v.id, "raw")),
            port_map.get((v.id, "gt")),
            port_map.get((v.id, "deid_dicom")),
        )
        for v in rows
    ], int(total)


def get_volume_detail(
    db: Session,
    volume_id: uuid.UUID,
    *,
    current_user: User | None = None,
    ip_address: str | None = None,
) -> VolumeDetailRead:
    volume = db.execute(
        select(Volume).where(Volume.id == volume_id, Volume.deleted_at.is_(None))
    ).scalar_one_or_none()
    if volume is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到指定的病例体数据",
        )
    if current_user is not None:
        ensure_project_access(
            db,
            current_user,
            volume.project_id,
            ip_address=ip_address,
            resource_type="volume",
            resource_id=volume.id,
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
    gt_artifact_id = next((a.id for a in artifacts if a.output_port == "gt"), None)
    deid_dicom_artifact_id = next((a.id for a in artifacts if a.output_port == "deid_dicom"), None)
    base = _build_volume_read(volume, raw_artifact_id, gt_artifact_id, deid_dicom_artifact_id)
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
    project_id: uuid.UUID | None = None,
    patient_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    anatomy_region: str | None = None,
    clinical_purpose: str | None = None,
    priority: str = "NORMAL",
    ip_address: str | None = None,
) -> VolumeRead:
    settings = get_settings()
    safe_name, source_format = validate_upload_filename(file.filename)

    if project_id is not None:
        proj = ensure_project_access(
            db,
            current_user,
            project_id,
            ip_address=ip_address,
            resource_type="volume",
            resource_id=project_id,
        )
        target_project_id = proj.id if proj is not None else get_or_create_default_project(db).id
    else:
        target_project_id = get_or_create_default_project(db).id

    norm_priority = priority if priority in ("NORMAL", "URGENT") else "NORMAL"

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
        project_id=target_project_id,
        patient_id=patient_id,
        category_id=category_id,
        anatomy_region=anatomy_region.strip() if anatomy_region else None,
        clinical_purpose=clinical_purpose.strip() if clinical_purpose else None,
        priority=norm_priority,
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
    ensure_project_access(
        db,
        current_user,
        volume.project_id,
        ip_address=ip_address,
        resource_type="volume",
        resource_id=volume.id,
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


def approve_volume_deid(
    db: Session,
    *,
    volume_id: uuid.UUID,
    current_user: User,
    note: str | None = None,
    ip_address: str | None = None,
) -> VolumeDetailRead:
    """Gate 1 approval: transition DICOM volume from PENDING_DEID_REVIEW -> READY."""
    from app.models.clinical import ClinicalRecord
    from app.services.notification_service import notify_users

    volume = db.execute(
        select(Volume).where(Volume.id == volume_id, Volume.deleted_at.is_(None)).with_for_update()
    ).scalar_one_or_none()
    if volume is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到指定的病例体数据",
        )
    ensure_project_access(
        db,
        current_user,
        volume.project_id,
        ip_address=ip_address,
        resource_type="volume",
        resource_id=volume.id,
    )
    if volume.status != "PENDING_DEID_REVIEW":
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="INVALID_VOLUME_STATUS",
            message=f"当前病例状态为 {volume.status}，仅待脱敏复核（PENDING_DEID_REVIEW）状态可执行门禁一放行",
            detail={"volume_status": volume.status},
        )

    volume.status = "READY"
    volume.error_message = None

    linked_records = list(
        db.execute(
            select(ClinicalRecord)
            .where(
                ClinicalRecord.volume_id == volume.id,
                ClinicalRecord.deleted_at.is_(None),
            )
            .with_for_update()
        )
        .scalars()
        .all()
    )
    requester_ids: list[uuid.UUID] = []
    for rec in linked_records:
        if rec.status == "REQUESTED":
            rec.status = "IMAGING_READY"
            rec.updated_at = datetime.now(UTC)
        requester_ids.append(rec.requester_id)

    notify_users(
        db,
        user_ids=[volume.created_by, *requester_ids],
        ntype="INGEST",
        title=f"DICOM 病例 {volume.code} 已通过脱敏放行",
        content=(
            f"核验人员 {current_user.display_name or current_user.username} 已放行脱敏报告，病例进入 READY 状态。"
            + (f" 备注：{note.strip()}" if note and note.strip() else "")
        ),
        link_path=f"/volumes/{volume.id}",
        exclude_user_id=current_user.id,
    )
    record_audit_log(
        db,
        action="VOLUME_DEID_APPROVED",
        resource_type="volume",
        user_id=current_user.id,
        resource_id=str(volume.id),
        detail={
            "code": volume.code,
            "note": note.strip() if note and note.strip() else None,
            "advanced_records": len(linked_records),
        },
        ip_address=ip_address,
    )
    db.commit()
    return get_volume_detail(db, volume.id, current_user=current_user, ip_address=ip_address)


def reject_volume_deid(
    db: Session,
    *,
    volume_id: uuid.UUID,
    current_user: User,
    reason: str,
    ip_address: str | None = None,
) -> VolumeDetailRead:
    """Gate 1 rejection: transition DICOM volume from PENDING_DEID_REVIEW -> REJECTED."""
    from app.models.clinical import ClinicalRecord
    from app.services.notification_service import notify_users

    clean_reason = reason.strip()
    if not clean_reason:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="REJECT_REASON_REQUIRED",
            message="拒绝脱敏放行时必须填写原因说明",
        )

    volume = db.execute(
        select(Volume).where(Volume.id == volume_id, Volume.deleted_at.is_(None)).with_for_update()
    ).scalar_one_or_none()
    if volume is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到指定的病例体数据",
        )
    ensure_project_access(
        db,
        current_user,
        volume.project_id,
        ip_address=ip_address,
        resource_type="volume",
        resource_id=volume.id,
    )
    if volume.status != "PENDING_DEID_REVIEW":
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="INVALID_VOLUME_STATUS",
            message=f"当前病例状态为 {volume.status}，仅待脱敏复核（PENDING_DEID_REVIEW）状态可执行拒绝操作",
            detail={"volume_status": volume.status},
        )

    volume.status = "REJECTED"
    volume.error_message = f"[DEID_REJECTED] {clean_reason}"

    requester_ids = list(
        db.execute(
            select(ClinicalRecord.requester_id).where(
                ClinicalRecord.volume_id == volume.id,
                ClinicalRecord.deleted_at.is_(None),
            )
        )
        .scalars()
        .all()
    )
    notify_users(
        db,
        user_ids=[volume.created_by, *requester_ids],
        ntype="INGEST",
        title=f"DICOM 病例 {volume.code} 脱敏复核未通过",
        content=f"核验拒绝原因：{clean_reason}。请核查原始序列或重新上传。",
        link_path=f"/volumes/{volume.id}",
    )
    record_audit_log(
        db,
        action="VOLUME_DEID_REJECTED",
        resource_type="volume",
        user_id=current_user.id,
        resource_id=str(volume.id),
        detail={"code": volume.code, "reason": clean_reason},
        ip_address=ip_address,
    )
    db.commit()
    return get_volume_detail(db, volume.id, current_user=current_user, ip_address=ip_address)


def _bbox_overlaps_3d(
    min_a: np.ndarray,
    max_a: np.ndarray,
    min_b: np.ndarray,
    max_b: np.ndarray,
) -> bool:
    return bool(np.all(max_a >= min_b) and np.all(max_b >= min_a))


async def bind_ground_truth_mask(
    db: Session,
    storage: StorageBackend,
    *,
    volume_id: uuid.UUID,
    file: UploadFile,
    current_user: User,
    ip_address: str | None = None,
) -> ArtifactRead:
    """Validate and bind (or replace unreferenced) Ground Truth mask without polluting READY status."""
    settings = get_settings()
    safe_name, gt_format = _validate_gt_filename(file.filename)

    volume = db.execute(
        select(Volume).where(Volume.id == volume_id, Volume.deleted_at.is_(None))
    ).scalar_one_or_none()
    if volume is None:
        await file.close()
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到指定的病例体数据",
        )
    try:
        ensure_project_access(
            db,
            current_user,
            volume.project_id,
            ip_address=ip_address,
            resource_type="volume",
            resource_id=volume.id,
        )
    except AppError:
        await file.close()
        raise
    if volume.status != "READY":
        await file.close()
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="VOLUME_NOT_READY",
            message=f"病例当前状态为 {volume.status}，须为 READY 才可绑定参考掩码（GT）",
        )

    raw_meta = volume.spatial_meta or {}
    raw_shape = raw_meta.get("shape")
    raw_affine_list = raw_meta.get("affine_4x4")
    if not (isinstance(raw_shape, list) and len(raw_shape) == 3 and isinstance(raw_affine_list, list)):
        await file.close()
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="MISSING_SPATIAL_META",
            message="病例缺少空间仿射元数据，无法校验参考掩码包围盒",
        )

    work_dir = storage.make_temp_work_dir(prefix=f"gt_{volume_id.hex[:8]}_")
    src_path = work_dir / safe_name
    try:
        total_bytes = 0
        with src_path.open("wb") as out_f:
            while True:
                chunk = await file.read(settings.upload_chunk_bytes)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > settings.max_upload_bytes:
                    raise AppError(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        code="VOLUME_TOO_LARGE",
                        message="参考掩码文件超过大小限制",
                    )
                out_f.write(chunk)
        if total_bytes == 0:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="EMPTY_FILE",
                message="参考掩码文件为空",
            )

        # Load & canonicalize to RAS+ uint8 while preserving discrete multi-labels (e.g. 1=left, 2=right)
        try:
            if gt_format == "NRRD":
                ras_data, ras_affine, _space, _stripped = load_nrrd_as_ras(src_path)
            else:
                ras_data, ras_affine, _space, _stripped = load_nifti_as_ras(src_path)
        except EngineError:
            raise

        gt_mask = to_uint8_mask(ras_data)
        if int(np.count_nonzero(gt_mask)) == 0:
            raise EmptyMaskError(message="参考掩码前景为空，请检查上传的标签文件")

        raw_affine = np.asarray(raw_affine_list, dtype=np.float64)
        raw_shape_t = (int(raw_shape[0]), int(raw_shape[1]), int(raw_shape[2]))
        raw_min, raw_max = compute_mask_bbox_ras(raw_shape_t, raw_affine)
        gt_min, gt_max = compute_mask_bbox_ras(gt_mask.shape, ras_affine, mask=gt_mask)
        if not _bbox_overlaps_3d(raw_min, raw_max, gt_min, gt_max):
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="GT_BBOX_NO_OVERLAP",
                message="参考掩码与病例原始 CT 的 RAS+ 物理包围盒不重叠，请确认病例匹配",
                detail={
                    "volume_bbox_mm": [raw_min.round(2).tolist(), raw_max.round(2).tolist()],
                    "gt_bbox_mm": [gt_min.round(2).tolist(), gt_max.round(2).tolist()],
                },
            )

        gt_local = work_dir / "gt.nii.gz"
        save_nifti_deterministic(gt_mask, ras_affine, gt_local, dtype=np.uint8)
        preview_grid = compute_preview_grid(raw_shape_t, raw_affine, max_dim=256)
        gt_preview_local = work_dir / "gt.preview.nii.gz"
        generate_preview_nifti(
            gt_local,
            gt_preview_local,
            target_grid=preview_grid,
            is_mask=True,
            max_dim=256,
        )
        gt_sha = compute_sha256(gt_local)
        gt_size = gt_local.stat().st_size
        gt_metrics = compute_artifact_metrics(ArtifactType.MASK_LABEL, gt_local)
        gt_metrics["source_format"] = gt_format
        gt_metrics["orientation_codes"] = "".join(nib.aff2axcodes(ras_affine))

        # Check GT_IN_USE inside FOR UPDATE lock on Volume before mutating DB or storing files.
        new_art_id = uuid.uuid4()
        db.execute(select(Volume).where(Volume.id == volume_id).with_for_update())
        existing_gt = db.execute(
            select(Artifact)
            .where(
                Artifact.volume_id == volume_id,
                Artifact.run_id.is_(None),
                Artifact.output_port == "gt",
            )
            .with_for_update()
        ).scalar_one_or_none()

        if existing_gt is not None:
            ref_count = int(
                db.execute(
                    select(func.count(EvaluationComparison.id)).where(
                        or_(
                            EvaluationComparison.baseline_artifact_id == existing_gt.id,
                            EvaluationComparison.candidate_artifact_id == existing_gt.id,
                        )
                    )
                ).scalar_one()
            )
            if ref_count > 0:
                raise AppError(
                    status_code=status.HTTP_409_CONFLICT,
                    code="GT_IN_USE",
                    message="当前参考掩码（GT）已被历史对比评测引用，禁止覆盖替换",
                    detail={"evaluation_count": ref_count, "gt_artifact_id": str(existing_gt.id)},
                )
            db.delete(existing_gt)
            db.flush()

        gt_key = storage.put_file_atomic(gt_local, f"volumes/{volume_id}/gt_{new_art_id.hex[:8]}.nii.gz")
        gt_prev_key = storage.put_file_atomic(
            gt_preview_local, f"volumes/{volume_id}/gt_{new_art_id.hex[:8]}.preview.nii.gz"
        )
        new_art = Artifact(
            id=new_art_id,
            volume_id=volume_id,
            run_id=None,
            source_node_execution_id=None,
            output_port="gt",
            artifact_type="MASK_LABEL",
            storage_key=gt_key,
            preview_storage_key=gt_prev_key,
            sha256=gt_sha,
            size_bytes=gt_size,
            artifact_metadata=gt_metrics,
        )
        db.add(new_art)
        record_audit_log(
            db,
            action="VOLUME_GT_BOUND",
            resource_type="volume",
            user_id=current_user.id,
            resource_id=str(volume_id),
            detail={"gt_artifact_id": str(new_art_id), "labels": gt_metrics.get("labels", [])},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(new_art)
        return ArtifactRead.model_validate(new_art)
    finally:
        await file.close()
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
