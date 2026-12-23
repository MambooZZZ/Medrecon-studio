"""Clinical records / reconstruction request service with SLA tracking and rule-engine persistence."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.clinical import ClinicalCategory, ClinicalRecord, Patient, Project
from app.models.artifact import Artifact
from app.models.evaluation import EvaluationComparison
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.clinical import (
    ClinicalRecordCreate,
    ClinicalRecordDetailRead,
    ClinicalRecordRead,
    ClinicalRecordUpdate,
    GeneratePlanRequest,
)
from app.services.audit_service import record_audit_log
from app.services.clinical_rule_engine import build_rule_reference_plan
from app.services.patient_service import validate_no_plaintext_phi
from app.services.project_service import (
    ensure_project_access,
    get_or_create_default_project,
    visible_project_condition,
)
from app.services.run_service import get_run_detail
from app.services.setting_service import get_urgent_sla_hours
from app.services.volume_service import get_volume_detail

URGENT_SLA_HOURS = 4
_SLA_TERMINAL_STATUSES = frozenset({"APPROVED", "DELIVERED", "CLOSED"})


def is_record_sla_overdue(
    record: ClinicalRecord,
    now: datetime | None = None,
    *,
    sla_hours: float | None = None,
) -> bool:
    if record.priority != "URGENT" or record.status in _SLA_TERMINAL_STATUSES:
        return False
    ref_now = now or datetime.now(UTC)
    created = record.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=UTC)
    hours = sla_hours if sla_hours is not None and sla_hours > 0 else URGENT_SLA_HOURS
    return (ref_now - created) > timedelta(hours=hours)


def _generate_record_no() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d")
    return f"CR-{stamp}-{secrets.token_hex(2).upper()}"


def _enrich_records(db: Session, rows: list[ClinicalRecord]) -> list[ClinicalRecordRead]:
    if not rows:
        return []
    pids = {r.project_id for r in rows}
    pat_ids = {r.patient_id for r in rows if r.patient_id}
    vol_ids = {r.volume_id for r in rows if r.volume_id}
    cat_ids = {r.category_id for r in rows if r.category_id}
    req_ids = {r.requester_id for r in rows}

    proj_map = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(pids))).all())
    pat_map = (
        {
            p.id: (p.display_alias, p.anon_code)
            for p in db.execute(select(Patient).where(Patient.id.in_(pat_ids))).scalars().all()
        }
        if pat_ids
        else {}
    )
    vol_map = (
        dict(db.execute(select(Volume.id, Volume.code).where(Volume.id.in_(vol_ids))).all())
        if vol_ids
        else {}
    )
    cat_map = (
        dict(
            db.execute(
                select(ClinicalCategory.id, ClinicalCategory.name).where(
                    ClinicalCategory.id.in_(cat_ids)
                )
            ).all()
        )
        if cat_ids
        else {}
    )
    user_map = {
        u.id: (u.display_name or u.username)
        for u in db.execute(select(User).where(User.id.in_(req_ids))).scalars().all()
    }

    now = datetime.now(UTC)
    sla_hours = get_urgent_sla_hours(db)
    out: list[ClinicalRecordRead] = []
    for r in rows:
        pat_alias, pat_code = pat_map.get(r.patient_id, (None, None)) if r.patient_id else (None, None)
        out.append(
            ClinicalRecordRead(
                id=r.id,
                record_no=r.record_no,
                project_id=r.project_id,
                project_name=proj_map.get(r.project_id),
                patient_id=r.patient_id,
                patient_alias=pat_alias,
                patient_anon_code=pat_code,
                volume_id=r.volume_id,
                volume_code=vol_map.get(r.volume_id) if r.volume_id else None,
                category_id=r.category_id,
                category_name=cat_map.get(r.category_id) if r.category_id else None,
                primary_run_id=r.primary_run_id,
                requester_id=r.requester_id,
                requester_name=user_map.get(r.requester_id),
                anatomy_region=r.anatomy_region,
                clinical_purpose=r.clinical_purpose,
                priority=r.priority,
                status=r.status,
                sla_overdue=is_record_sla_overdue(r, now=now, sla_hours=sla_hours),
                clinical_assessment=r.clinical_assessment,
                findings_markdown=r.findings_markdown,
                reference_plan=r.reference_plan,
                created_at=r.created_at,
                updated_at=r.updated_at,
            )
        )
    return out


def list_clinical_records(
    db: Session,
    *,
    current_user: User,
    project_id: uuid.UUID | None = None,
    patient_id: uuid.UUID | None = None,
    category_id: uuid.UUID | None = None,
    record_status: str | None = None,
    priority: str | None = None,
    q: str | None = None,
    page: int = 1,
    size: int = 20,
    ip_address: str | None = None,
) -> tuple[list[ClinicalRecordRead], int]:
    filters = [ClinicalRecord.deleted_at.is_(None)]
    if project_id is not None:
        ensure_project_access(
            db,
            current_user,
            project_id,
            ip_address=ip_address,
            resource_type="clinical_record_list",
            resource_id=project_id,
        )
        filters.append(ClinicalRecord.project_id == project_id)
    else:
        vis = visible_project_condition(current_user, ClinicalRecord.project_id)
        if vis is not None:
            filters.append(vis)

    if patient_id is not None:
        filters.append(ClinicalRecord.patient_id == patient_id)
    if category_id is not None:
        filters.append(ClinicalRecord.category_id == category_id)
    if record_status:
        filters.append(ClinicalRecord.status == record_status)
    if priority:
        filters.append(ClinicalRecord.priority == priority)
    if q and q.strip():
        kw = f"%{q.strip()}%"
        filters.append(
            or_(
                ClinicalRecord.record_no.ilike(kw),
                ClinicalRecord.anatomy_region.ilike(kw),
                ClinicalRecord.clinical_purpose.ilike(kw),
            )
        )

    total = int(db.execute(select(func.count(ClinicalRecord.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(ClinicalRecord)
            .where(*filters)
            .order_by(
                (ClinicalRecord.priority == "URGENT").desc(),
                ClinicalRecord.created_at.desc(),
            )
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return _enrich_records(db, rows), total


def create_clinical_record(
    db: Session,
    *,
    payload: ClinicalRecordCreate,
    current_user: User,
    ip_address: str | None = None,
) -> ClinicalRecordRead:
    validate_no_plaintext_phi(payload.findings_markdown)

    if payload.project_id is not None:
        proj = ensure_project_access(
            db,
            current_user,
            payload.project_id,
            ip_address=ip_address,
            resource_type="clinical_record",
            resource_id=payload.project_id,
        )
        target_project_id = proj.id if proj is not None else get_or_create_default_project(db).id
    else:
        target_project_id = get_or_create_default_project(db).id

    if payload.patient_id is not None:
        patient = db.execute(
            select(Patient).where(Patient.id == payload.patient_id, Patient.deleted_at.is_(None))
        ).scalar_one_or_none()
        if patient is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="PATIENT_NOT_FOUND",
                message="指定的脱敏患者不存在",
            )
        ensure_project_access(
            db,
            current_user,
            patient.project_id,
            ip_address=ip_address,
            resource_type="patient",
            resource_id=patient.id,
        )
        if patient.project_id != target_project_id:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="CROSS_PROJECT_REFERENCE",
                message="所选患者不属于当前项目空间",
            )

    if payload.category_id is not None:
        cat = db.get(ClinicalCategory, payload.category_id)
        if cat is None or not cat.is_active:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_CATEGORY",
                message="指定的临床分类不存在或已停用",
            )

    initial_status = "REQUESTED"
    if payload.volume_id is not None:
        volume = db.execute(
            select(Volume).where(Volume.id == payload.volume_id, Volume.deleted_at.is_(None))
        ).scalar_one_or_none()
        if volume is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="VOLUME_NOT_FOUND",
                message="指定的影像病例不存在",
            )
        ensure_project_access(
            db,
            current_user,
            volume.project_id,
            ip_address=ip_address,
            resource_type="volume",
            resource_id=volume.id,
        )
        if volume.status == "READY":
            initial_status = "IMAGING_READY"

    now = datetime.now(UTC)
    record = ClinicalRecord(
        id=uuid.uuid4(),
        record_no=_generate_record_no(),
        project_id=target_project_id,
        patient_id=payload.patient_id,
        volume_id=payload.volume_id,
        category_id=payload.category_id,
        requester_id=current_user.id,
        anatomy_region=payload.anatomy_region.strip(),
        clinical_purpose=payload.clinical_purpose.strip(),
        priority=payload.priority,
        status=initial_status,
        clinical_assessment=payload.clinical_assessment,
        findings_markdown=payload.findings_markdown.strip() if payload.findings_markdown else None,
        created_at=now,
        updated_at=now,
    )
    db.add(record)
    record_audit_log(
        db,
        action="CLINICAL_RECORD_CREATED",
        resource_type="clinical_record",
        user_id=current_user.id,
        resource_id=str(record.id),
        detail={
            "record_no": record.record_no,
            "project_id": str(record.project_id),
            "priority": record.priority,
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(record)
    return _enrich_records(db, [record])[0]


def get_clinical_record_detail(
    db: Session,
    *,
    record_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> ClinicalRecordDetailRead:
    record = db.execute(
        select(ClinicalRecord).where(
            ClinicalRecord.id == record_id,
            ClinicalRecord.deleted_at.is_(None),
        )
    ).scalar_one_or_none()
    if record is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CLINICAL_RECORD_NOT_FOUND",
            message="未找到指定的重建委托单/交付记录",
        )
    ensure_project_access(
        db,
        current_user,
        record.project_id,
        ip_address=ip_address,
        resource_type="clinical_record",
        resource_id=record.id,
    )

    base = _enrich_records(db, [record])[0]
    volume_detail = None
    if record.volume_id is not None:
        try:
            volume_detail = get_volume_detail(
                db,
                record.volume_id,
                current_user=current_user,
                ip_address=ip_address,
            )
        except AppError:
            volume_detail = None

    primary_run_detail = None
    if record.primary_run_id is not None:
        try:
            primary_run_detail = get_run_detail(
                db,
                record.primary_run_id,
                current_user=current_user,
                reconcile=False,
                ip_address=ip_address,
            )
        except AppError:
            primary_run_detail = None

    return ClinicalRecordDetailRead(
        **base.model_dump(),
        volume_detail=volume_detail,
        primary_run_detail=primary_run_detail,
    )


def update_clinical_record(
    db: Session,
    *,
    record_id: uuid.UUID,
    payload: ClinicalRecordUpdate,
    current_user: User,
    ip_address: str | None = None,
) -> ClinicalRecordRead:
    validate_no_plaintext_phi(payload.findings_markdown)

    record = db.execute(
        select(ClinicalRecord)
        .where(ClinicalRecord.id == record_id, ClinicalRecord.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if record is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CLINICAL_RECORD_NOT_FOUND",
            message="未找到指定的重建委托单/交付记录",
        )
    ensure_project_access(
        db,
        current_user,
        record.project_id,
        ip_address=ip_address,
        resource_type="clinical_record",
        resource_id=record.id,
    )

    # Validate all referenced entities, project permissions, and status transitions BEFORE mutating ORM state.
    resolved_patient: Patient | None = None
    if payload.patient_id is not None:
        pat = db.execute(
            select(Patient).where(Patient.id == payload.patient_id, Patient.deleted_at.is_(None))
        ).scalar_one_or_none()
        if pat is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="PATIENT_NOT_FOUND",
                message="指定的脱敏患者不存在",
            )
        ensure_project_access(
            db, current_user, pat.project_id, ip_address=ip_address, resource_type="patient", resource_id=pat.id
        )
        if pat.project_id != record.project_id:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="CROSS_PROJECT_REFERENCE",
                message="所选受试者不属于当前项目空间",
            )
        resolved_patient = pat

    resolved_category: ClinicalCategory | None = None
    if payload.category_id is not None:
        cat = db.get(ClinicalCategory, payload.category_id)
        if cat is None:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_CATEGORY",
                message="指定的临床分类不存在",
            )
        resolved_category = cat

    resolved_volume: Volume | None = None
    if payload.volume_id is not None:
        vol = db.execute(
            select(Volume).where(Volume.id == payload.volume_id, Volume.deleted_at.is_(None))
        ).scalar_one_or_none()
        if vol is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="VOLUME_NOT_FOUND",
                message="指定的影像病例不存在",
            )
        ensure_project_access(
            db, current_user, vol.project_id, ip_address=ip_address, resource_type="volume", resource_id=vol.id
        )
        resolved_volume = vol

    resolved_run: PipelineRun | None = None
    if payload.primary_run_id is not None:
        run = db.execute(
            select(PipelineRun).where(
                PipelineRun.id == payload.primary_run_id,
                PipelineRun.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if run is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="RUN_NOT_FOUND",
                message="指定的重建运行记录不存在",
            )
        run_vol = db.get(Volume, run.volume_id)
        if run_vol is not None:
            ensure_project_access(
                db, current_user, run_vol.project_id, ip_address=ip_address, resource_type="pipeline_run", resource_id=run.id
            )
        resolved_run = run

    if payload.status is not None and payload.status != record.status:
        if payload.status == "APPROVED":
            raise AppError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="STATUS_CHANGE_FORBIDDEN",
                message="定稿状态（APPROVED）仅可由门禁二质控审阅签收触发，禁止通过编辑接口直接修改",
            )
        if current_user.role == "CLINICIAN" and payload.status in {"IN_REVIEW", "APPROVED", "DELIVERED"}:
            raise AppError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="STATUS_CHANGE_FORBIDDEN",
                message="需求发起方无权直接将委托单置为审阅中、已定稿或已交付状态",
            )

    # All validations passed — now apply ORM mutations atomically.
    changes: dict[str, Any] = {}
    if resolved_patient is not None:
        record.patient_id = resolved_patient.id
        changes["patient_id"] = str(resolved_patient.id)

    if resolved_category is not None:
        record.category_id = resolved_category.id
        changes["category_id"] = str(resolved_category.id)

    if resolved_volume is not None:
        record.volume_id = resolved_volume.id
        changes["volume_id"] = str(resolved_volume.id)
        if record.status == "REQUESTED" and resolved_volume.status == "READY":
            record.status = "IMAGING_READY"

    if resolved_run is not None:
        record.primary_run_id = resolved_run.id
        if record.volume_id is None:
            record.volume_id = resolved_run.volume_id
        changes["primary_run_id"] = str(resolved_run.id)

    if payload.anatomy_region is not None and payload.anatomy_region.strip() != record.anatomy_region:
        record.anatomy_region = payload.anatomy_region.strip()
        changes["anatomy_region"] = record.anatomy_region
    if payload.clinical_purpose is not None and payload.clinical_purpose.strip() != record.clinical_purpose:
        record.clinical_purpose = payload.clinical_purpose.strip()
        changes["clinical_purpose"] = record.clinical_purpose
    if payload.priority is not None and payload.priority != record.priority:
        record.priority = payload.priority
        changes["priority"] = record.priority
    if payload.status is not None and payload.status != record.status:
        changes["status"] = {"from": record.status, "to": payload.status}
        record.status = payload.status
    if payload.clinical_assessment is not None:
        record.clinical_assessment = payload.clinical_assessment
        changes["clinical_assessment"] = True
    if payload.findings_markdown is not None:
        record.findings_markdown = payload.findings_markdown.strip() or None
        changes["findings_markdown"] = True

    record.updated_at = datetime.now(UTC)
    if changes:
        record_audit_log(
            db,
            action="CLINICAL_RECORD_UPDATED",
            resource_type="clinical_record",
            user_id=current_user.id,
            resource_id=str(record.id),
            detail={"record_no": record.record_no, "changes": changes},
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(record)

    return _enrich_records(db, [record])[0]


def generate_clinical_plan(
    db: Session,
    *,
    record_id: uuid.UUID,
    payload: GeneratePlanRequest,
    current_user: User,
    ip_address: str | None = None,
) -> ClinicalRecordRead:
    validate_no_plaintext_phi(payload.findings_markdown)

    record = db.execute(
        select(ClinicalRecord)
        .where(ClinicalRecord.id == record_id, ClinicalRecord.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if record is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CLINICAL_RECORD_NOT_FOUND",
            message="未找到指定的重建委托单/交付记录",
        )
    ensure_project_access(
        db,
        current_user,
        record.project_id,
        ip_address=ip_address,
        resource_type="clinical_record",
        resource_id=record.id,
    )

    if payload.clinical_assessment is not None:
        record.clinical_assessment = payload.clinical_assessment
    if payload.findings_markdown is not None:
        record.findings_markdown = payload.findings_markdown.strip() or None

    category = db.get(ClinicalCategory, record.category_id) if record.category_id else None
    volume = db.get(Volume, record.volume_id) if record.volume_id else None
    primary_run = db.get(PipelineRun, record.primary_run_id) if record.primary_run_id else None
    node_executions: list[NodeExecution] | None = None
    evaluation_count = 0
    if primary_run is not None:
        node_executions = list(
            db.execute(
                select(NodeExecution)
                .where(
                    NodeExecution.run_id == primary_run.id,
                    NodeExecution.status == "SUCCEEDED",
                )
                .order_by(NodeExecution.finished_at.asc().nulls_first(), NodeExecution.id.asc())
            )
            .scalars()
            .all()
        )
        run_art_ids = list(
            db.execute(select(Artifact.id).where(Artifact.run_id == primary_run.id)).scalars().all()
        )
        if run_art_ids:
            evaluation_count = int(
                db.execute(
                    select(func.count(EvaluationComparison.id)).where(
                        or_(
                            EvaluationComparison.baseline_artifact_id.in_(run_art_ids),
                            EvaluationComparison.candidate_artifact_id.in_(run_art_ids),
                        )
                    )
                ).scalar_one()
            )

    plan = build_rule_reference_plan(
        record,
        category=category,
        volume=volume,
        primary_run=primary_run,
        node_executions=node_executions,
        evaluation_count=evaluation_count,
        scale_type_override=payload.scale_type,
    )
    record.reference_plan = plan
    record.updated_at = datetime.now(UTC)

    record_audit_log(
        db,
        action="CLINICAL_PLAN_GENERATED",
        resource_type="clinical_record",
        user_id=current_user.id,
        resource_id=str(record.id),
        detail={
            "record_no": record.record_no,
            "channel": plan["channel"],
            "scale_type": plan["scale_type"],
            "severity_grade": plan["rule_plan"]["severity_grade"],
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(record)
    return _enrich_records(db, [record])[0]


def soft_delete_clinical_record(
    db: Session,
    *,
    record_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> None:
    record = db.execute(
        select(ClinicalRecord)
        .where(ClinicalRecord.id == record_id, ClinicalRecord.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if record is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="CLINICAL_RECORD_NOT_FOUND",
            message="未找到指定的重建委托单/交付记录",
        )
    ensure_project_access(
        db,
        current_user,
        record.project_id,
        ip_address=ip_address,
        resource_type="clinical_record",
        resource_id=record.id,
    )
    if current_user.role != "ADMIN" and record.requester_id != current_user.id:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅管理员或委托发起人可删除该记录",
        )
    record.deleted_at = datetime.now(UTC)
    record_audit_log(
        db,
        action="CLINICAL_RECORD_DELETED",
        resource_type="clinical_record",
        user_id=current_user.id,
        resource_id=str(record.id),
        detail={"record_no": record.record_no},
        ip_address=ip_address,
    )
    db.commit()
