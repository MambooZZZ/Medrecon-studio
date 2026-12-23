"""Recycle bin service for listing and safely restoring soft-deleted domain records."""

from __future__ import annotations

import uuid

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.clinical import ClinicalRecord, Patient, Project
from app.models.pipeline import PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.governance import (
    RecycleBinItemRead,
    RecycleBinRestoreResponse,
    RecycleResourceType,
)
from app.services.audit_service import record_audit_log
from app.services.project_service import ensure_project_access, visible_project_condition


def list_recycle_bin(
    db: Session,
    *,
    current_user: User,
    resource_type: RecycleResourceType | None = None,
) -> list[RecycleBinItemRead]:
    is_admin = current_user.role == "ADMIN"
    items: list[RecycleBinItemRead] = []
    project_ids: set[uuid.UUID] = set()
    owner_ids: set[uuid.UUID] = set()

    if resource_type in (None, "volume"):
        v_filters = [Volume.deleted_at.is_not(None)]
        if not is_admin:
            v_filters.append(Volume.created_by == current_user.id)
            vis = visible_project_condition(current_user, Volume.project_id)
            if vis is not None:
                v_filters.append(vis)
        vols = list(db.execute(select(Volume).where(*v_filters)).scalars().all())
        for v in vols:
            if v.project_id:
                project_ids.add(v.project_id)
            if v.created_by:
                owner_ids.add(v.created_by)
            items.append(
                RecycleBinItemRead(
                    resource_type="volume",
                    id=v.id,
                    label=v.code,
                    subtitle=f"{v.source_format} · {v.status}",
                    project_id=v.project_id,
                    owner_id=v.created_by,
                    deleted_at=v.deleted_at,  # type: ignore[arg-type]
                )
            )

    if resource_type in (None, "patient"):
        p_filters = [Patient.deleted_at.is_not(None)]
        if not is_admin:
            p_filters.append(Patient.created_by == current_user.id)
            vis = visible_project_condition(current_user, Patient.project_id)
            if vis is not None:
                p_filters.append(vis)
        pats = list(db.execute(select(Patient).where(*p_filters)).scalars().all())
        for p in pats:
            project_ids.add(p.project_id)
            if p.created_by:
                owner_ids.add(p.created_by)
            items.append(
                RecycleBinItemRead(
                    resource_type="patient",
                    id=p.id,
                    label=f"{p.anon_code} · {p.display_alias}",
                    subtitle=f"档案状态：{p.care_status}",
                    project_id=p.project_id,
                    owner_id=p.created_by,
                    deleted_at=p.deleted_at,  # type: ignore[arg-type]
                )
            )

    if resource_type in (None, "clinical_record"):
        c_filters = [ClinicalRecord.deleted_at.is_not(None)]
        if not is_admin:
            c_filters.append(ClinicalRecord.requester_id == current_user.id)
            vis = visible_project_condition(current_user, ClinicalRecord.project_id)
            if vis is not None:
                c_filters.append(vis)
        recs = list(db.execute(select(ClinicalRecord).where(*c_filters)).scalars().all())
        for r in recs:
            project_ids.add(r.project_id)
            owner_ids.add(r.requester_id)
            items.append(
                RecycleBinItemRead(
                    resource_type="clinical_record",
                    id=r.id,
                    label=f"{r.record_no} · {r.anatomy_region}",
                    subtitle=r.clinical_purpose,
                    project_id=r.project_id,
                    owner_id=r.requester_id,
                    deleted_at=r.deleted_at,  # type: ignore[arg-type]
                )
            )

    if resource_type in (None, "run"):
        r_filters = [PipelineRun.deleted_at.is_not(None)]
        if not is_admin:
            r_filters.append(PipelineRun.triggered_by == current_user.id)
        runs = list(db.execute(select(PipelineRun).where(*r_filters)).scalars().all())
        vol_ids = {r.volume_id for r in runs}
        vol_map = (
            {v.id: v for v in db.execute(select(Volume).where(Volume.id.in_(vol_ids))).scalars().all()}
            if vol_ids
            else {}
        )
        for r in runs:
            v = vol_map.get(r.volume_id)
            pid = v.project_id if v else None
            if not is_admin and pid is not None:
                try:
                    ensure_project_access(db, current_user, pid, resource_type="pipeline_run", resource_id=r.id)
                except AppError:
                    continue
            if pid:
                project_ids.add(pid)
            owner_ids.add(r.triggered_by)
            items.append(
                RecycleBinItemRead(
                    resource_type="run",
                    id=r.id,
                    label=f"Run {str(r.id)[:8]}",
                    subtitle=f"病例 {v.code if v else str(r.volume_id)[:8]} · {r.status}",
                    project_id=pid,
                    owner_id=r.triggered_by,
                    deleted_at=r.deleted_at,  # type: ignore[arg-type]
                )
            )

    proj_map = (
        dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(project_ids))).all())
        if project_ids
        else {}
    )
    user_map = (
        {
            u.id: (u.display_name or u.username)
            for u in db.execute(select(User).where(User.id.in_(owner_ids))).scalars().all()
        }
        if owner_ids
        else {}
    )
    for item in items:
        if item.project_id:
            item.project_name = proj_map.get(item.project_id)
        if item.owner_id:
            item.owner_name = user_map.get(item.owner_id)

    items.sort(key=lambda x: x.deleted_at, reverse=True)
    return items


def restore_recycle_bin_item(
    db: Session,
    *,
    resource_type: RecycleResourceType,
    resource_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> RecycleBinRestoreResponse:
    is_admin = current_user.role == "ADMIN"

    if resource_type == "volume":
        obj = db.execute(
            select(Volume).where(Volume.id == resource_id, Volume.deleted_at.is_not(None)).with_for_update()
        ).scalar_one_or_none()
        if obj is None:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="NOT_FOUND", message="回收站中未找到该病例")
        ensure_project_access(db, current_user, obj.project_id, ip_address=ip_address, resource_type="volume", resource_id=obj.id)
        if not is_admin and obj.created_by != current_user.id:
            raise AppError(status_code=status.HTTP_403_FORBIDDEN, code="FORBIDDEN", message="仅管理员或创建者可恢复该病例")
        conflict = db.execute(
            select(Volume.id).where(Volume.code == obj.code, Volume.deleted_at.is_(None))
        ).scalar_one_or_none()
        if conflict is not None:
            raise AppError(status_code=status.HTTP_409_CONFLICT, code="RESTORE_CONFLICT", message=f"病例编号 {obj.code} 已被在用记录占用，无法恢复")
        obj.deleted_at = None
        label = obj.code

    elif resource_type == "patient":
        obj = db.execute(
            select(Patient).where(Patient.id == resource_id, Patient.deleted_at.is_not(None)).with_for_update()
        ).scalar_one_or_none()
        if obj is None:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="NOT_FOUND", message="回收站中未找到该脱敏受试者")
        ensure_project_access(db, current_user, obj.project_id, ip_address=ip_address, resource_type="patient", resource_id=obj.id)
        if not is_admin and obj.created_by != current_user.id:
            raise AppError(status_code=status.HTTP_403_FORBIDDEN, code="FORBIDDEN", message="仅管理员或建档人可恢复该受试者")
        conflict = db.execute(
            select(Patient.id).where(Patient.anon_code == obj.anon_code, Patient.deleted_at.is_(None))
        ).scalar_one_or_none()
        if conflict is not None:
            raise AppError(status_code=status.HTTP_409_CONFLICT, code="RESTORE_CONFLICT", message=f"匿名编码 {obj.anon_code} 已被在用档案占用，无法恢复")
        obj.deleted_at = None
        label = obj.anon_code

    elif resource_type == "clinical_record":
        obj = db.execute(
            select(ClinicalRecord)
            .where(ClinicalRecord.id == resource_id, ClinicalRecord.deleted_at.is_not(None))
            .with_for_update()
        ).scalar_one_or_none()
        if obj is None:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="NOT_FOUND", message="回收站中未找到该重建委托单")
        ensure_project_access(db, current_user, obj.project_id, ip_address=ip_address, resource_type="clinical_record", resource_id=obj.id)
        if not is_admin and obj.requester_id != current_user.id:
            raise AppError(status_code=status.HTTP_403_FORBIDDEN, code="FORBIDDEN", message="仅管理员或委托发起人可恢复该委托单")
        conflict = db.execute(
            select(ClinicalRecord.id).where(
                ClinicalRecord.record_no == obj.record_no,
                ClinicalRecord.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if conflict is not None:
            raise AppError(status_code=status.HTTP_409_CONFLICT, code="RESTORE_CONFLICT", message=f"委托单号 {obj.record_no} 已被占用，无法恢复")
        obj.deleted_at = None
        label = obj.record_no

    else:  # run
        obj = db.execute(
            select(PipelineRun)
            .where(PipelineRun.id == resource_id, PipelineRun.deleted_at.is_not(None))
            .with_for_update()
        ).scalar_one_or_none()
        if obj is None:
            raise AppError(status_code=status.HTTP_404_NOT_FOUND, code="NOT_FOUND", message="回收站中未找到该重建运行记录")
        vol = db.get(Volume, obj.volume_id)
        if vol is None or vol.deleted_at is not None:
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="PARENT_VOLUME_DELETED",
                message="关联的影像病例仍在回收站中，请先恢复对应影像病例",
            )
        ensure_project_access(db, current_user, vol.project_id, ip_address=ip_address, resource_type="pipeline_run", resource_id=obj.id)
        if not is_admin and obj.triggered_by != current_user.id:
            raise AppError(status_code=status.HTTP_403_FORBIDDEN, code="FORBIDDEN", message="仅管理员或任务执行人可恢复该运行记录")
        obj.deleted_at = None
        label = str(obj.id)[:8]

    record_audit_log(
        db,
        action="RECYCLE_BIN_RESTORED",
        resource_type=resource_type,
        user_id=current_user.id,
        resource_id=str(resource_id),
        detail={"label": label},
        ip_address=ip_address,
    )
    db.commit()
    return RecycleBinRestoreResponse(
        resource_type=resource_type,
        id=resource_id,
        restored=True,
        message=f"已成功恢复 {label}",
    )
