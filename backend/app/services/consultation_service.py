"""Slimmed Positioning A consultation message service (RECORD | PROJECT scoped, PG + 3s polling)."""

from __future__ import annotations

import uuid

from fastapi import status
from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.artifact import Artifact
from app.models.clinical import ClinicalRecord
from app.models.governance import ConsultationMessage, ReviewTask
from app.models.pipeline import PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.governance import (
    ConsultationMessageCreate,
    ConsultationMessageRead,
    ConsultationScopeType,
)
from app.services.audit_service import record_audit_log
from app.services.notification_service import notify_users
from app.services.patient_service import validate_no_plaintext_phi
from app.services.project_service import ensure_project_access


def _resolve_scope(
    db: Session,
    *,
    scope_type: ConsultationScopeType,
    scope_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> tuple[uuid.UUID, str, str, list[uuid.UUID]]:
    """Verify project whitelist access for RECORD or PROJECT scope and collect participant IDs."""
    prev_senders = list(
        db.execute(
            select(ConsultationMessage.sender_id)
            .where(
                ConsultationMessage.scope_type == scope_type,
                ConsultationMessage.scope_id == scope_id,
            )
            .distinct()
        )
        .scalars()
        .all()
    )

    if scope_type == "RECORD":
        record = db.execute(
            select(ClinicalRecord).where(
                ClinicalRecord.id == scope_id,
                ClinicalRecord.deleted_at.is_(None),
            )
        ).scalar_one_or_none()
        if record is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="CLINICAL_RECORD_NOT_FOUND",
                message="未找到指定的重建委托单",
            )
        ensure_project_access(
            db,
            current_user,
            record.project_id,
            ip_address=ip_address,
            resource_type="consultation_record",
            resource_id=record.id,
        )
        participants: list[uuid.UUID] = [record.requester_id, *prev_senders]
        if record.primary_run_id is not None:
            run = db.get(PipelineRun, record.primary_run_id)
            if run is not None:
                participants.append(run.triggered_by)
        review_rows = db.execute(
            select(ReviewTask.assignee_id, ReviewTask.submitted_by).where(
                ReviewTask.record_id == record.id
            )
        ).all()
        for aid, sid in review_rows:
            participants.append(aid)
            participants.append(sid)
        return (
            record.project_id,
            f"委托单 {record.record_no}",
            f"/clinical-records/{record.id}",
            participants,
        )

    # PROJECT scope
    project = ensure_project_access(
        db,
        current_user,
        scope_id,
        ip_address=ip_address,
        resource_type="consultation_project",
        resource_id=scope_id,
    )
    assert project is not None
    participants = list(prev_senders)
    if project.created_by is not None:
        participants.append(project.created_by)
    return (
        project.id,
        f"项目 {project.name}",
        "/clinical-records",
        participants,
    )


def _enrich_messages(
    db: Session, rows: list[ConsultationMessage]
) -> list[ConsultationMessageRead]:
    if not rows:
        return []
    sender_ids = {r.sender_id for r in rows}
    art_ids = {r.attachment_artifact_id for r in rows if r.attachment_artifact_id is not None}

    users = {
        u.id: u
        for u in db.execute(select(User).where(User.id.in_(sender_ids))).scalars().all()
    }
    arts = (
        {
            a.id: a
            for a in db.execute(select(Artifact).where(Artifact.id.in_(art_ids))).scalars().all()
        }
        if art_ids
        else {}
    )
    out: list[ConsultationMessageRead] = []
    for r in rows:
        u = users.get(r.sender_id)
        art = arts.get(r.attachment_artifact_id) if r.attachment_artifact_id else None
        caption = None
        if art is not None:
            meta = art.artifact_metadata or {}
            caption = str(meta.get("caption") or f"{art.artifact_type} ({str(art.id)[:8]})")
        out.append(
            ConsultationMessageRead(
                id=r.id,
                scope_type=r.scope_type,
                scope_id=r.scope_id,
                sender_id=r.sender_id,
                sender_name=(u.display_name or u.username) if u else None,
                sender_role=u.role if u else None,
                msg_type=r.msg_type,
                content=r.content,
                attachment_artifact_id=r.attachment_artifact_id,
                attachment_caption=caption,
                created_at=r.created_at,
            )
        )
    return out


def list_consultation_messages(
    db: Session,
    *,
    scope_type: ConsultationScopeType,
    scope_id: uuid.UUID,
    current_user: User,
    after_id: uuid.UUID | None = None,
    limit: int = 50,
    ip_address: str | None = None,
) -> tuple[list[ConsultationMessageRead], int]:
    _resolve_scope(
        db,
        scope_type=scope_type,
        scope_id=scope_id,
        current_user=current_user,
        ip_address=ip_address,
    )
    base_filters = [
        ConsultationMessage.scope_type == scope_type,
        ConsultationMessage.scope_id == scope_id,
    ]
    total = int(
        db.execute(select(func.count(ConsultationMessage.id)).where(*base_filters)).scalar_one()
    )

    filters = list(base_filters)
    if after_id is not None:
        anchor = db.execute(
            select(ConsultationMessage).where(
                ConsultationMessage.id == after_id,
                *base_filters,
            )
        ).scalar_one_or_none()
        if anchor is not None:
            filters.append(
                tuple_(ConsultationMessage.created_at, ConsultationMessage.id)
                > (anchor.created_at, anchor.id)
            )

    rows = list(
        db.execute(
            select(ConsultationMessage)
            .where(*filters)
            .order_by(ConsultationMessage.created_at.asc(), ConsultationMessage.id.asc())
            .limit(max(1, min(limit, 200)))
        )
        .scalars()
        .all()
    )
    return _enrich_messages(db, rows), total


def create_consultation_message(
    db: Session,
    *,
    payload: ConsultationMessageCreate,
    current_user: User,
    ip_address: str | None = None,
) -> ConsultationMessageRead:
    clean_content = payload.content.strip()
    if not clean_content:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="EMPTY_MESSAGE",
            message="讨论内容不能为空",
        )
    validate_no_plaintext_phi(clean_content)

    project_id, scope_label, link_path, participants = _resolve_scope(
        db,
        scope_type=payload.scope_type,
        scope_id=payload.scope_id,
        current_user=current_user,
        ip_address=ip_address,
    )

    if payload.attachment_artifact_id is not None:
        art = db.get(Artifact, payload.attachment_artifact_id)
        if art is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="ARTIFACT_NOT_FOUND",
                message="引用的截图或产物不存在",
            )
        vol = db.get(Volume, art.volume_id)
        if vol is None or vol.deleted_at is not None or vol.project_id != project_id:
            raise AppError(
                status_code=status.HTTP_403_FORBIDDEN,
                code="CROSS_PROJECT_ARTIFACT",
                message="引用的截图或产物不属于当前项目空间",
            )

    msg = ConsultationMessage(
        id=uuid.uuid4(),
        scope_type=payload.scope_type,
        scope_id=payload.scope_id,
        sender_id=current_user.id,
        msg_type=payload.msg_type,
        content=clean_content,
        attachment_artifact_id=payload.attachment_artifact_id,
    )
    db.add(msg)

    sender_label = current_user.display_name or current_user.username
    notify_users(
        db,
        user_ids=participants,
        ntype="CONSULT",
        title=f"质控讨论新回复 · {scope_label}",
        content=f"{sender_label}：{clean_content[:120]}",
        link_path=link_path,
        exclude_user_id=current_user.id,
    )
    record_audit_log(
        db,
        action="CONSULTATION_MESSAGE_SENT",
        resource_type="consultation_message",
        user_id=current_user.id,
        resource_id=str(msg.id),
        detail={
            "scope_type": msg.scope_type,
            "scope_id": str(msg.scope_id),
            "msg_type": msg.msg_type,
            "has_attachment": msg.attachment_artifact_id is not None,
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(msg)
    return _enrich_messages(db, [msg])[0]
