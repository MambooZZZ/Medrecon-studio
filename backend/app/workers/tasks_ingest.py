"""Asynchronous single-volume ingestion task running on q_compute."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path

from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.deid import ingest_single_volume
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.logging import get_logger
from app.core.storage import get_storage
from app.models.artifact import Artifact
from app.models.volume import Volume
from app.services.notification_service import notify_users
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


def run_ingest_volume(
    volume_id_str: str,
    quarantine_file_key: str,
    quarantine_dir_key: str,
) -> None:
    """Core synchronous ingestion logic (invoked by Celery worker or integration tests)."""
    volume_id = uuid.UUID(volume_id_str)
    settings = get_settings()
    storage = get_storage()
    session_factory = get_session_factory()
    work_dir: Path | None = None

    try:
        src_path = storage.resolve_path(quarantine_file_key)
        work_dir = storage.make_temp_work_dir(prefix=f"ingest_{volume_id.hex[:8]}_")
        result = ingest_single_volume(
            src_path,
            work_dir,
            preview_max_dim=256,
            deid_salt=settings.deid_salt,
        )

        raw_key = storage.put_file_atomic(result.raw_path, f"volumes/{volume_id}/raw.nii.gz")
        preview_key = storage.put_file_atomic(
            result.preview_path, f"volumes/{volume_id}/raw.preview.nii.gz"
        )
        deid_zip_key: str | None = None
        if result.deid_dicom_zip_path is not None and result.deid_dicom_zip_path.exists():
            deid_zip_key = storage.put_file_atomic(
                result.deid_dicom_zip_path, f"volumes/{volume_id}/dicom_deid.zip"
            )

        with session_factory() as db:
            volume = db.execute(
                select(Volume).where(Volume.id == volume_id).with_for_update()
            ).scalar_one_or_none()
            if volume is None or volume.deleted_at is not None:
                logger.warning("Volume %s missing or soft-deleted during ingest; discarding", volume_id)
                return

            existing = db.execute(
                select(Artifact).where(
                    Artifact.volume_id == volume.id,
                    Artifact.run_id.is_(None),
                    Artifact.output_port == "raw",
                )
            ).scalar_one_or_none()
            if existing is None:
                artifact = Artifact(
                    volume_id=volume.id,
                    run_id=None,
                    source_node_execution_id=None,
                    output_port="raw",
                    artifact_type="CT_VOLUME_HU",
                    storage_key=raw_key,
                    preview_storage_key=preview_key,
                    sha256=result.raw_sha256,
                    size_bytes=result.raw_size_bytes,
                    artifact_metadata={
                        "preview_size_bytes": result.preview_size_bytes,
                        "orientation_codes": result.spatial_meta["orientation_codes"],
                        "shape": result.spatial_meta["shape"],
                        "spacing_mm": result.spatial_meta["spacing_mm"],
                        "hu_valid": result.spatial_meta["hu_valid"],
                    },
                )
                db.add(artifact)

            if deid_zip_key is not None and result.deid_dicom_sha256 and result.deid_dicom_size_bytes is not None:
                existing_zip = db.execute(
                    select(Artifact).where(
                        Artifact.volume_id == volume.id,
                        Artifact.run_id.is_(None),
                        Artifact.output_port == "deid_dicom",
                    )
                ).scalar_one_or_none()
                if existing_zip is None:
                    db.add(
                        Artifact(
                            volume_id=volume.id,
                            run_id=None,
                            source_node_execution_id=None,
                            output_port="deid_dicom",
                            artifact_type="DICOM_ZIP",
                            storage_key=deid_zip_key,
                            preview_storage_key=None,
                            sha256=result.deid_dicom_sha256,
                            size_bytes=result.deid_dicom_size_bytes,
                            artifact_metadata={
                                "slice_count": result.deid_report.get("primary_series_slice_count"),
                                "profile": result.deid_report.get("profile"),
                            },
                        )
                    )

            volume.source_format = result.source_format
            volume.spatial_meta = result.spatial_meta
            volume.deid_report = result.deid_report
            target_status = "PENDING_DEID_REVIEW" if result.source_format == "DICOM" else "READY"
            volume.status = target_status
            volume.error_message = None

            if volume.created_by is not None:
                if target_status == "PENDING_DEID_REVIEW":
                    notify_users(
                        db,
                        user_ids=[volume.created_by],
                        ntype="INGEST",
                        title=f"DICOM 病例 {volume.code} 待脱敏复核放行",
                        content="DICOM PS3.15 脱敏与 RAS+ 转换已完成，请核验脱敏报告后执行门禁一放行。",
                        link_path=f"/volumes/{volume.id}",
                    )
                else:
                    notify_users(
                        db,
                        user_ids=[volume.created_by],
                        ntype="INGEST",
                        title=f"影像病例 {volume.code} 入库完成",
                        content=f"{result.source_format} 影像已标准化为 RAS+ 并进入 READY 状态，可发起三维重建。",
                        link_path=f"/volumes/{volume.id}",
                    )

            db.commit()
            logger.info("Ingested volume %s (%s) -> %s", volume.id, volume.source_format, target_status)

    except EngineError as exc:
        logger.warning("Volume %s ingest failed with %s", volume_id, exc.code)
        _mark_volume_failed(session_factory, volume_id, f"[{exc.code}] {exc.message}")
    except Exception as exc:
        logger.exception("Unexpected error ingesting volume %s: %s", volume_id, type(exc).__name__)
        _mark_volume_failed(session_factory, volume_id, "影像入库转换失败，请检查文件格式与完整性")
    finally:
        if work_dir is not None and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        try:
            storage.remove_dir(quarantine_dir_key)
        except Exception as cleanup_exc:
            logger.warning(
                "Failed to cleanup quarantine dir %s: %s", quarantine_dir_key, type(cleanup_exc).__name__
            )


def _mark_volume_failed(session_factory, volume_id: uuid.UUID, message: str) -> None:
    with session_factory() as db:
        volume = db.execute(
            select(Volume).where(Volume.id == volume_id).with_for_update()
        ).scalar_one_or_none()
        if volume is not None and volume.deleted_at is None:
            volume.status = "FAILED"
            volume.error_message = message
            if volume.created_by is not None:
                notify_users(
                    db,
                    user_ids=[volume.created_by],
                    ntype="INGEST",
                    title=f"影像病例 {volume.code} 入库失败",
                    content=message,
                    link_path=f"/volumes/{volume.id}",
                )
            db.commit()


@celery_app.task(name="app.workers.tasks_ingest.ingest_volume")
def ingest_volume(
    volume_id_str: str,
    quarantine_file_key: str,
    quarantine_dir_key: str,
) -> None:
    run_ingest_volume(volume_id_str, quarantine_file_key, quarantine_dir_key)
