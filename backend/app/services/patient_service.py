"""De-identified patient archive service with strict plaintext PHI rejection."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.clinical import ClinicalRecord, Patient, Project
from app.models.user import User
from app.models.volume import Volume
from app.schemas.clinical import PatientCreate, PatientUpdate
from app.services.audit_service import record_audit_log
from app.services.project_service import (
    ensure_project_access,
    get_or_create_default_project,
    visible_project_condition,
)

# Chinese 18-digit Resident ID, legacy 15-digit ID, and 11-digit mainland mobile patterns.
_ID_18_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
)
_ID_15_RE = re.compile(
    r"(?<!\d)[1-9]\d{5}\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}(?!\d)"
)
_MOBILE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")


def validate_no_plaintext_phi(*values: str | None) -> None:
    """Reject inputs containing probable resident ID numbers or mobile phone numbers."""
    for raw in values:
        if not raw:
            continue
        text = raw.strip()
        if _ID_18_RE.search(text) or _ID_15_RE.search(text):
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="PHI_INPUT_REJECTED",
                message="检测到疑似明文身份证号，患者档案严禁录入明文个人身份信息（PHI）",
                detail={"pattern": "id_card"},
            )
        if _MOBILE_RE.search(text):
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="PHI_INPUT_REJECTED",
                message="检测到疑似明文手机号，患者档案严禁录入明文个人身份信息（PHI）",
                detail={"pattern": "mobile_phone"},
            )


def _enrich_patients(db: Session, rows: list[Patient]) -> list[dict[str, Any]]:
    if not rows:
        return []
    pids = [p.project_id for p in rows]
    pat_ids = [p.id for p in rows]

    proj_names = dict(
        db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all()
    )
    vol_counts = dict(
        db.execute(
            select(Volume.patient_id, func.count(Volume.id))
            .where(Volume.patient_id.in_(pat_ids), Volume.deleted_at.is_(None))
            .group_by(Volume.patient_id)
        ).all()
    )
    rec_counts = dict(
        db.execute(
            select(ClinicalRecord.patient_id, func.count(ClinicalRecord.id))
            .where(ClinicalRecord.patient_id.in_(pat_ids), ClinicalRecord.deleted_at.is_(None))
            .group_by(ClinicalRecord.patient_id)
        ).all()
    )

    return [
        {
            "id": p.id,
            "project_id": p.project_id,
            "project_name": proj_names.get(p.project_id),
            "anon_code": p.anon_code,
            "display_alias": p.display_alias,
            "gender": p.gender,
            "age_group": p.age_group,
            "care_status": p.care_status,
            "notes": p.notes,
            "created_by": p.created_by,
            "created_at": p.created_at,
            "volume_count": int(vol_counts.get(p.id, 0)),
            "record_count": int(rec_counts.get(p.id, 0)),
        }
        for p in rows
    ]


def list_patients(
    db: Session,
    *,
    current_user: User,
    project_id: uuid.UUID | None = None,
    care_status: str | None = None,
    q: str | None = None,
    page: int = 1,
    size: int = 20,
    ip_address: str | None = None,
) -> tuple[list[dict[str, Any]], int]:
    filters = [Patient.deleted_at.is_(None)]
    if project_id is not None:
        ensure_project_access(
            db,
            current_user,
            project_id,
            ip_address=ip_address,
            resource_type="patient_list",
            resource_id=project_id,
        )
        filters.append(Patient.project_id == project_id)
    else:
        vis = visible_project_condition(current_user, Patient.project_id)
        if vis is not None:
            filters.append(vis)

    if care_status:
        filters.append(Patient.care_status == care_status)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        filters.append(or_(Patient.anon_code.ilike(kw), Patient.display_alias.ilike(kw)))

    total = int(db.execute(select(func.count(Patient.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(Patient)
            .where(*filters)
            .order_by(Patient.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return _enrich_patients(db, rows), total


def create_patient(
    db: Session,
    *,
    payload: PatientCreate,
    current_user: User,
    ip_address: str | None = None,
) -> dict[str, Any]:
    validate_no_plaintext_phi(payload.anon_code, payload.display_alias, payload.notes)

    if payload.project_id is not None:
        project = ensure_project_access(
            db,
            current_user,
            payload.project_id,
            ip_address=ip_address,
            resource_type="patient",
            resource_id=payload.project_id,
        )
        target_project_id = project.id if project is not None else get_or_create_default_project(db).id
    else:
        target_project_id = get_or_create_default_project(db).id

    anon_code = payload.anon_code.strip()
    existing = db.execute(
        select(Patient).where(Patient.anon_code == anon_code, Patient.deleted_at.is_(None))
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="PATIENT_CODE_EXISTS",
            message=f"脱敏患者编号 '{anon_code}' 已存在",
        )

    patient = Patient(
        id=uuid.uuid4(),
        project_id=target_project_id,
        anon_code=anon_code,
        display_alias=payload.display_alias.strip(),
        gender=payload.gender,
        age_group=payload.age_group.strip() if payload.age_group else None,
        care_status=payload.care_status,
        notes=payload.notes.strip() if payload.notes else None,
        created_by=current_user.id,
    )
    db.add(patient)
    record_audit_log(
        db,
        action="PATIENT_CREATED",
        resource_type="patient",
        user_id=current_user.id,
        resource_id=str(patient.id),
        detail={"anon_code": patient.anon_code, "project_id": str(patient.project_id)},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(patient)
    return _enrich_patients(db, [patient])[0]


def get_patient_detail(
    db: Session,
    *,
    patient_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> tuple[dict[str, Any], list[Volume], list[ClinicalRecord]]:
    patient = db.execute(
        select(Patient).where(Patient.id == patient_id, Patient.deleted_at.is_(None))
    ).scalar_one_or_none()
    if patient is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PATIENT_NOT_FOUND",
            message="未找到指定的脱敏患者档案",
        )
    ensure_project_access(
        db,
        current_user,
        patient.project_id,
        ip_address=ip_address,
        resource_type="patient",
        resource_id=patient.id,
    )
    volumes = list(
        db.execute(
            select(Volume)
            .where(Volume.patient_id == patient.id, Volume.deleted_at.is_(None))
            .order_by(Volume.created_at.desc())
        )
        .scalars()
        .all()
    )
    records = list(
        db.execute(
            select(ClinicalRecord)
            .where(ClinicalRecord.patient_id == patient.id, ClinicalRecord.deleted_at.is_(None))
            .order_by(ClinicalRecord.created_at.desc())
        )
        .scalars()
        .all()
    )
    return _enrich_patients(db, [patient])[0], volumes, records


def update_patient(
    db: Session,
    *,
    patient_id: uuid.UUID,
    payload: PatientUpdate,
    current_user: User,
    ip_address: str | None = None,
) -> dict[str, Any]:
    validate_no_plaintext_phi(payload.display_alias, payload.notes)

    patient = db.execute(
        select(Patient)
        .where(Patient.id == patient_id, Patient.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if patient is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PATIENT_NOT_FOUND",
            message="未找到指定的脱敏患者档案",
        )
    ensure_project_access(
        db,
        current_user,
        patient.project_id,
        ip_address=ip_address,
        resource_type="patient",
        resource_id=patient.id,
    )
    if current_user.role != "ADMIN" and patient.created_by != current_user.id:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅管理员或建档人可编辑该患者档案",
        )

    changes: dict[str, Any] = {}
    if payload.display_alias is not None and payload.display_alias.strip() != patient.display_alias:
        changes["display_alias"] = payload.display_alias.strip()
        patient.display_alias = payload.display_alias.strip()
    if payload.gender is not None and payload.gender != patient.gender:
        changes["gender"] = payload.gender
        patient.gender = payload.gender
    if payload.age_group is not None:
        val = payload.age_group.strip() or None
        if val != patient.age_group:
            changes["age_group"] = val
            patient.age_group = val
    if payload.care_status is not None and payload.care_status != patient.care_status:
        changes["care_status"] = {"from": patient.care_status, "to": payload.care_status}
        patient.care_status = payload.care_status
    if payload.notes is not None:
        val = payload.notes.strip() or None
        if val != patient.notes:
            changes["notes"] = True
            patient.notes = val

    if changes:
        record_audit_log(
            db,
            action="PATIENT_UPDATED",
            resource_type="patient",
            user_id=current_user.id,
            resource_id=str(patient.id),
            detail={"anon_code": patient.anon_code, "changes": changes},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(patient)

    return _enrich_patients(db, [patient])[0]


def soft_delete_patient(
    db: Session,
    *,
    patient_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> None:
    patient = db.execute(
        select(Patient)
        .where(Patient.id == patient_id, Patient.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if patient is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="PATIENT_NOT_FOUND",
            message="未找到指定的脱敏患者档案",
        )
    ensure_project_access(
        db,
        current_user,
        patient.project_id,
        ip_address=ip_address,
        resource_type="patient",
        resource_id=patient.id,
    )
    if current_user.role != "ADMIN" and patient.created_by != current_user.id:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅管理员或建档人可删除该患者档案",
        )
    patient.deleted_at = datetime.now(UTC)
    record_audit_log(
        db,
        action="PATIENT_DELETED",
        resource_type="patient",
        user_id=current_user.id,
        resource_id=str(patient.id),
        detail={"anon_code": patient.anon_code},
        ip_address=ip_address,
    )
    db.commit()
