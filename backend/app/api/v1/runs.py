"""Pipeline run triggering, polling detail, listing, and soft delete endpoints."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.errors import AppError
from app.core.security import get_current_user, require_roles
from app.core.storage import StorageBackend, get_storage
from app.models.pipeline import PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.common import PaginatedResponse
from app.schemas.pipeline import RunCreate, RunDetailRead, RunLineageRead, RunRead
from app.schemas.volume import ArtifactRead
from app.services.project_service import ensure_project_access
from app.services.report_builder import generate_run_docx_report, generate_run_html_report
from app.services.run_service import (
    cancel_run,
    create_run,
    get_run_detail,
    get_run_lineage,
    list_runs,
    rerun_run,
    soft_delete_run,
)
from app.services.screenshot_service import save_run_screenshot

router = APIRouter(prefix="/runs", tags=["runs"])


@router.post("", response_model=RunRead, status_code=status.HTTP_202_ACCEPTED)
def create_run_endpoint(
    payload: RunCreate,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> RunRead:
    ip = request.client.host if request.client else None
    return create_run(db, payload=payload, current_user=current_user, ip_address=ip)


def _ensure_run_project_access(
    db: Session,
    run_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> None:
    run = db.get(PipelineRun, run_id)
    if run is None or run.deleted_at is not None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的重建运行记录",
        )
    vol = db.get(Volume, run.volume_id)
    if vol is not None:
        ensure_project_access(
            db,
            current_user,
            vol.project_id,
            ip_address=ip_address,
            resource_type="pipeline_run",
            resource_id=run.id,
        )


@router.get("", response_model=PaginatedResponse[RunRead])
def list_runs_endpoint(
    request: Request,
    project_id: uuid.UUID | None = Query(default=None),
    volume_id: uuid.UUID | None = Query(default=None),
    batch_id: uuid.UUID | None = Query(default=None),
    review_status: str | None = Query(default=None),
    run_status: str | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaginatedResponse[RunRead]:
    ip = request.client.host if request.client else None
    items, total = list_runs(
        db,
        volume_id=volume_id,
        page=page,
        size=size,
        current_user=current_user,
        project_id=project_id,
        run_status=run_status,
        batch_id=batch_id,
        review_status=review_status,
        ip_address=ip,
    )
    return PaginatedResponse(items=items, total=total, page=page, size=size)


@router.get("/{run_id}", response_model=RunDetailRead)
def get_run_endpoint(
    run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RunDetailRead:
    ip = request.client.host if request.client else None
    return get_run_detail(
        db, run_id, reconcile=True, current_user=current_user, ip_address=ip
    )


@router.post("/{run_id}/cancel", response_model=RunRead)
def cancel_run_endpoint(
    run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> RunRead:
    ip = request.client.host if request.client else None
    return cancel_run(db, run_id=run_id, current_user=current_user, ip_address=ip)


@router.post("/{run_id}/rerun", response_model=RunRead, status_code=status.HTTP_202_ACCEPTED)
def rerun_run_endpoint(
    run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> RunRead:
    ip = request.client.host if request.client else None
    return rerun_run(db, run_id=run_id, current_user=current_user, ip_address=ip)


@router.get("/{run_id}/lineage", response_model=RunLineageRead)
def get_run_lineage_endpoint(
    run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RunLineageRead:
    ip = request.client.host if request.client else None
    return get_run_lineage(db, run_id, current_user=current_user, ip_address=ip)


@router.post("/{run_id}/screenshots", response_model=ArtifactRead, status_code=status.HTTP_201_CREATED)
async def upload_run_screenshot_endpoint(
    run_id: uuid.UUID,
    request: Request,
    file: UploadFile = File(...),
    caption: str | None = Form(default=None),
    view_mode: str | None = Form(default=None),
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER", "REVIEWER")),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> ArtifactRead:
    ip = request.client.host if request.client else None
    _ensure_run_project_access(db, run_id, current_user, ip_address=ip)
    return await save_run_screenshot(
        db,
        storage,
        run_id=run_id,
        file=file,
        current_user=current_user,
        caption=caption,
        view_mode=view_mode,
        ip_address=ip,
    )


@router.post("/{run_id}/report", response_model=ArtifactRead, status_code=status.HTTP_201_CREATED)
def create_run_report_endpoint(
    run_id: uuid.UUID,
    request: Request,
    report_format: Literal["html", "docx"] = Query(default="html", alias="format"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    storage: StorageBackend = Depends(get_storage),
) -> ArtifactRead:
    ip = request.client.host if request.client else None
    _ensure_run_project_access(db, run_id, current_user, ip_address=ip)
    if report_format == "docx":
        return generate_run_docx_report(
            db,
            storage,
            run_id=run_id,
            current_user=current_user,
            ip_address=ip,
        )
    return generate_run_html_report(
        db,
        storage,
        run_id=run_id,
        current_user=current_user,
        ip_address=ip,
    )


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run_endpoint(
    run_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(require_roles("ADMIN", "RESEARCHER")),
    db: Session = Depends(get_db),
) -> Response:
    ip = request.client.host if request.client else None
    soft_delete_run(db, run_id=run_id, current_user=current_user, ip_address=ip)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
