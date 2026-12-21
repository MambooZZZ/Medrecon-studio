"""Run screenshot PNG validation, storage, and Artifact registration."""

from __future__ import annotations

import shutil
import uuid

from fastapi import UploadFile, status
from medrecon_engine.core.io import compute_sha256
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.storage import StorageBackend
from app.models.artifact import Artifact
from app.models.pipeline import PipelineRun
from app.models.user import User
from app.schemas.volume import ArtifactRead
from app.services.audit_service import record_audit_log

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_SCREENSHOT_BYTES = 20 * 1024 * 1024  # 20 MiB


async def save_run_screenshot(
    db: Session,
    storage: StorageBackend,
    *,
    run_id: uuid.UUID,
    file: UploadFile,
    current_user: User,
    caption: str | None = None,
    view_mode: str | None = None,
    ip_address: str | None = None,
) -> ArtifactRead:
    run = db.execute(
        select(PipelineRun).where(PipelineRun.id == run_id, PipelineRun.deleted_at.is_(None))
    ).scalar_one_or_none()
    if run is None:
        await file.close()
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的重建运行记录",
        )

    art_id = uuid.uuid4()
    work_dir = storage.make_temp_work_dir(prefix=f"shot_{run_id.hex[:8]}_")
    local_path = work_dir / f"{art_id.hex[:8]}.png"
    try:
        total = 0
        header_buf = bytearray()
        with local_path.open("wb") as out_f:
            while True:
                chunk = await file.read(256 * 1024)
                if not chunk:
                    break
                if len(header_buf) < len(PNG_MAGIC):
                    need = len(PNG_MAGIC) - len(header_buf)
                    header_buf.extend(chunk[:need])
                total += len(chunk)
                if total > MAX_SCREENSHOT_BYTES:
                    raise AppError(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        code="SCREENSHOT_TOO_LARGE",
                        message="截图文件超过 20 MB 大小限制",
                    )
                out_f.write(chunk)

        if total < len(PNG_MAGIC) or bytes(header_buf) != PNG_MAGIC:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_PNG",
                message="仅支持有效的 PNG 截图文件",
            )

        sha = compute_sha256(local_path)
        dest_key = storage.put_file_atomic(
            local_path, f"runs/{run_id}/screenshots/{art_id.hex[:8]}.png"
        )
        art = Artifact(
            id=art_id,
            volume_id=run.volume_id,
            run_id=run.id,
            source_node_execution_id=None,
            output_port="screenshot",
            artifact_type="SCREENSHOT_PNG",
            storage_key=dest_key,
            preview_storage_key=None,
            sha256=sha,
            size_bytes=total,
            artifact_metadata={
                "caption": (caption or "").strip()[:200] or None,
                "view_mode": (view_mode or "").strip()[:64] or None,
                "captured_by": current_user.username,
            },
        )
        db.add(art)
        record_audit_log(
            db,
            action="SCREENSHOT_UPLOADED",
            resource_type="artifact",
            user_id=current_user.id,
            resource_id=str(art.id),
            detail={"run_id": str(run_id), "size_bytes": total},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(art)
        return ArtifactRead.model_validate(art)
    finally:
        await file.close()
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
