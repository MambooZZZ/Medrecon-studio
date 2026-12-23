"""Gate 2 QC review service: submission, RAS coordinate comments, transfer, and SoD sign-off."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.artifact import Artifact
from app.models.clinical import ClinicalRecord, Project
from app.models.governance import ReviewComment, ReviewTask
from app.models.pipeline import PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.governance import (
    ReviewCommentCreate,
    ReviewCommentRead,
    ReviewDecisionRequest,
    ReviewerOptionRead,
    ReviewTaskCreate,
    ReviewTaskDetailRead,
    ReviewTaskRead,
    ReviewTransferRequest,
)
from app.services.audit_service import record_audit_log
from app.services.notification_service import notify_users
from app.services.project_service import ensure_project_access, visible_project_condition

OPEN_REVIEW_STATUSES = frozenset({"PENDING_REVIEW", "IN_REVIEW"})


def _display_user(user: User | None) -> str | None:
    if user is None:
        return None
    return user.display_name or user.username


def list_assignable_reviewers(db: Session) -> list[ReviewerOptionRead]:
    """Return active REVIEWER and ADMIN accounts for submission/transfer selectors."""
    rows = list(
        db.execute(
            select(User)
            .where(User.is_active.is_(True), User.role.in_(("REVIEWER", "ADMIN")))
            .order_by((User.role != "REVIEWER").asc(), User.username.asc())
        )
        .scalars()
        .all()
    )
    return [
        ReviewerOptionRead(
            id=u.id,
            username=u.username,
            display_name=u.display_name,
            department=u.department,
            role=u.role,
        )
        for u in rows
    ]


def _enrich_review_tasks(db: Session, tasks: list[ReviewTask]) -> list[ReviewTaskRead]:
    if not tasks:
        return []
    task_ids = [t.id for t in tasks]
    run_ids = {t.run_id for t in tasks}
    rec_ids = {t.record_id for t in tasks if t.record_id is not None}

    runs = {
        r.id: r
        for r in db.execute(select(PipelineRun).where(PipelineRun.id.in_(run_ids))).scalars().all()
    }
    vol_ids = {r.volume_id for r in runs.values()}
    vols = (
        {
            v.id: v
            for v in db.execute(select(Volume).where(Volume.id.in_(vol_ids))).scalars().all()
        }
        if vol_ids
        else {}
    )
    proj_ids = {v.project_id for v in vols.values() if v.project_id is not None}
    proj_map = (
        dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(proj_ids))).all())
        if proj_ids
        else {}
    )
    rec_map = (
        dict(
            db.execute(
                select(ClinicalRecord.id, ClinicalRecord.record_no).where(
                    ClinicalRecord.id.in_(rec_ids)
                )
            ).all()
        )
        if rec_ids
        else {}
    )
    user_ids: set[uuid.UUID] = set()
    for t in tasks:
        user_ids.add(t.submitted_by)
        user_ids.add(t.assignee_id)
        if t.reviewed_by:
            user_ids.add(t.reviewed_by)
    for r in runs.values():
        user_ids.add(r.triggered_by)
    user_map = (
        {
            u.id: (u.display_name or u.username)
            for u in db.execute(select(User).where(User.id.in_(user_ids))).scalars().all()
        }
        if user_ids
        else {}
    )
    comment_counts = dict(
        db.execute(
            select(ReviewComment.review_task_id, func.count(ReviewComment.id))
            .where(ReviewComment.review_task_id.in_(task_ids))
            .group_by(ReviewComment.review_task_id)
        ).all()
    )

    out: list[ReviewTaskRead] = []
    for t in tasks:
        run = runs.get(t.run_id)
        vol = vols.get(run.volume_id) if run is not None else None
        out.append(
            ReviewTaskRead(
                id=t.id,
                run_id=t.run_id,
                record_id=t.record_id,
                record_no=rec_map.get(t.record_id) if t.record_id else None,
                volume_id=vol.id if vol else (run.volume_id if run else None),
                volume_code=vol.code if vol else None,
                project_id=vol.project_id if vol else None,
                project_name=proj_map.get(vol.project_id) if vol and vol.project_id else None,
                run_triggered_by=run.triggered_by if run else None,
                run_triggered_by_name=user_map.get(run.triggered_by) if run else None,
                submitted_by=t.submitted_by,
                submitted_by_name=user_map.get(t.submitted_by),
                assignee_id=t.assignee_id,
                assignee_name=user_map.get(t.assignee_id),
                round_no=t.round_no,
                status=t.status,
                decision_note=t.decision_note,
                reviewed_by=t.reviewed_by,
                reviewed_by_name=user_map.get(t.reviewed_by) if t.reviewed_by else None,
                reviewed_at=t.reviewed_at,
                comment_count=int(comment_counts.get(t.id, 0)),
                created_at=t.created_at,
            )
        )
    return out


def _enrich_comments(db: Session, comments: list[ReviewComment]) -> list[ReviewCommentRead]:
    if not comments:
        return []
    author_ids = {c.author_id for c in comments}
    user_map = {
        u.id: (u.display_name or u.username)
        for u in db.execute(select(User).where(User.id.in_(author_ids))).scalars().all()
    }
    return [
        ReviewCommentRead(
            id=c.id,
            review_task_id=c.review_task_id,
            author_id=c.author_id,
            author_name=user_map.get(c.author_id),
            defect_type=c.defect_type,
            severity=c.severity,
            ras_coords=c.ras_coords,
            content=c.content,
            screenshot_artifact_id=c.screenshot_artifact_id,
            created_at=c.created_at,
        )
        for c in comments
    ]


def list_review_tasks(
    db: Session,
    *,
    current_user: User,
    project_id: uuid.UUID | None = None,
    review_status: str | None = None,
    assignee_filter: str | None = None,
    run_id: uuid.UUID | None = None,
    record_id: uuid.UUID | None = None,
    page: int = 1,
    size: int = 20,
    ip_address: str | None = None,
) -> tuple[list[ReviewTaskRead], int]:
    vol_filters = [Volume.deleted_at.is_(None)]
    if project_id is not None:
        ensure_project_access(
            db,
            current_user,
            project_id,
            ip_address=ip_address,
            resource_type="review_list",
            resource_id=project_id,
        )
        vol_filters.append(Volume.project_id == project_id)
    else:
        vis = visible_project_condition(current_user, Volume.project_id)
        if vis is not None:
            vol_filters.append(vis)

    visible_run_ids = (
        select(PipelineRun.id)
        .join(Volume, Volume.id == PipelineRun.volume_id)
        .where(PipelineRun.deleted_at.is_(None), *vol_filters)
    )
    filters = [ReviewTask.run_id.in_(visible_run_ids)]
    if review_status:
        filters.append(ReviewTask.status == review_status)
    if assignee_filter:
        if assignee_filter == "me":
            filters.append(ReviewTask.assignee_id == current_user.id)
        else:
            try:
                filters.append(ReviewTask.assignee_id == uuid.UUID(assignee_filter))
            except ValueError as exc:
                raise AppError(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    code="INVALID_ASSIGNEE_ID",
                    message="assignee_id 参数格式无效",
                ) from exc
    if run_id is not None:
        filters.append(ReviewTask.run_id == run_id)
    if record_id is not None:
        filters.append(ReviewTask.record_id == record_id)

    total = int(db.execute(select(func.count(ReviewTask.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(ReviewTask)
            .where(*filters)
            .order_by(
                ReviewTask.status.in_(tuple(OPEN_REVIEW_STATUSES)).desc(),
                ReviewTask.created_at.desc(),
            )
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return _enrich_review_tasks(db, rows), total


def create_review_task(
    db: Session,
    *,
    payload: ReviewTaskCreate,
    current_user: User,
    ip_address: str | None = None,
) -> ReviewTaskRead:
    run = db.execute(
        select(PipelineRun)
        .where(PipelineRun.id == payload.run_id, PipelineRun.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if run is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的重建运行记录",
        )
    vol = db.execute(
        select(Volume).where(Volume.id == run.volume_id, Volume.deleted_at.is_(None))
    ).scalar_one_or_none()
    if vol is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到关联的影像病例",
        )
    ensure_project_access(
        db,
        current_user,
        vol.project_id,
        ip_address=ip_address,
        resource_type="pipeline_run",
        resource_id=run.id,
    )
    if run.status != "SUCCEEDED":
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="RUN_NOT_SUCCEEDED",
            message=f"当前运行状态为 {run.status}，仅已完成的重建任务可提交质控审阅",
            detail={"run_status": run.status},
        )

    open_existing = db.execute(
        select(ReviewTask).where(
            ReviewTask.run_id == run.id,
            ReviewTask.status.in_(tuple(OPEN_REVIEW_STATUSES)),
        )
    ).scalar_one_or_none()
    if open_existing is not None:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="REVIEW_ALREADY_OPEN",
            message="该重建运行已存在进行中的审阅单，请勿重复提审",
            detail={"review_task_id": str(open_existing.id)},
        )

    assignee = db.get(User, payload.assignee_id)
    if assignee is None or not assignee.is_active or assignee.role not in ("REVIEWER", "ADMIN"):
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_REVIEWER",
            message="指定的质控审阅员不存在、已停用或不具备审阅权限",
        )

    record: ClinicalRecord | None = None
    if payload.record_id is not None:
        record = db.execute(
            select(ClinicalRecord)
            .where(ClinicalRecord.id == payload.record_id, ClinicalRecord.deleted_at.is_(None))
            .with_for_update()
        ).scalar_one_or_none()
        if record is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="CLINICAL_RECORD_NOT_FOUND",
                message="指定的重建委托单不存在",
            )
        ensure_project_access(
            db,
            current_user,
            record.project_id,
            ip_address=ip_address,
            resource_type="clinical_record",
            resource_id=record.id,
        )
    else:
        record = db.execute(
            select(ClinicalRecord)
            .where(
                ClinicalRecord.deleted_at.is_(None),
                ClinicalRecord.primary_run_id == run.id,
            )
            .order_by(ClinicalRecord.created_at.desc())
            .limit(1)
            .with_for_update()
        ).scalar_one_or_none()

    if record is not None:
        prev_round = db.execute(
            select(func.max(ReviewTask.round_no)).where(ReviewTask.record_id == record.id)
        ).scalar_one()
    else:
        prev_round = db.execute(
            select(func.max(ReviewTask.round_no)).where(ReviewTask.run_id == run.id)
        ).scalar_one()
    round_no = int(prev_round or 0) + 1

    task = ReviewTask(
        id=uuid.uuid4(),
        run_id=run.id,
        record_id=record.id if record is not None else None,
        submitted_by=current_user.id,
        assignee_id=assignee.id,
        round_no=round_no,
        status="PENDING_REVIEW",
        decision_note=payload.note.strip() if payload.note and payload.note.strip() else None,
    )
    db.add(task)
    run.review_status = "PENDING_REVIEW"

    if record is not None:
        record.primary_run_id = run.id
        if record.volume_id is None:
            record.volume_id = run.volume_id
        if record.status not in ("APPROVED", "DELIVERED", "CLOSED"):
            record.status = "IN_REVIEW"
        record.updated_at = datetime.now(UTC)

    link_path = f"/clinical-records/{record.id}" if record is not None else f"/runs/{run.id}"
    notify_users(
        db,
        user_ids=[assignee.id],
        ntype="REVIEW",
        title=f"新质控审阅待办（第 {round_no} 轮）· {vol.code}",
        content=(
            f"{_display_user(current_user)} 已提交 Run {str(run.id)[:8]} 供质控核验"
            + (f"（关联委托单 {record.record_no}）" if record is not None else "")
            + "。"
        ),
        link_path=link_path,
    )
    record_audit_log(
        db,
        action="REVIEW_SUBMITTED",
        resource_type="review_task",
        user_id=current_user.id,
        resource_id=str(task.id),
        detail={
            "run_id": str(run.id),
            "record_id": str(record.id) if record else None,
            "assignee_id": str(assignee.id),
            "round_no": round_no,
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(task)
    return _enrich_review_tasks(db, [task])[0]


def get_review_task_detail(
    db: Session,
    *,
    review_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> ReviewTaskDetailRead:
    task = db.get(ReviewTask, review_id)
    if task is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="REVIEW_TASK_NOT_FOUND",
            message="未找到指定的质控审阅单",
        )
    run = db.get(PipelineRun, task.run_id)
    vol = db.get(Volume, run.volume_id) if run is not None else None
    if vol is not None:
        ensure_project_access(
            db,
            current_user,
            vol.project_id,
            ip_address=ip_address,
            resource_type="review_task",
            resource_id=task.id,
        )

    base = _enrich_review_tasks(db, [task])[0]
    comments = list(
        db.execute(
            select(ReviewComment)
            .where(ReviewComment.review_task_id == task.id)
            .order_by(ReviewComment.created_at.asc())
        )
        .scalars()
        .all()
    )
    if task.record_id is not None:
        history = list(
            db.execute(
                select(ReviewTask)
                .where(ReviewTask.record_id == task.record_id)
                .order_by(ReviewTask.round_no.desc(), ReviewTask.created_at.desc())
            )
            .scalars()
            .all()
        )
    else:
        history = list(
            db.execute(
                select(ReviewTask)
                .where(ReviewTask.run_id == task.run_id)
                .order_by(ReviewTask.round_no.desc(), ReviewTask.created_at.desc())
            )
            .scalars()
            .all()
        )
    return ReviewTaskDetailRead(
        **base.model_dump(),
        comments=_enrich_comments(db, comments),
        history_rounds=_enrich_review_tasks(db, history),
    )


def add_review_comment(
    db: Session,
    *,
    review_id: uuid.UUID,
    payload: ReviewCommentCreate,
    current_user: User,
    ip_address: str | None = None,
) -> ReviewCommentRead:
    task_ref = db.get(ReviewTask, review_id)
    if task_ref is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="REVIEW_TASK_NOT_FOUND",
            message="未找到指定的质控审阅单",
        )
    # Lock PipelineRun first, then ReviewTask (consistent lock ordering).
    run = db.execute(
        select(PipelineRun).where(PipelineRun.id == task_ref.run_id).with_for_update()
    ).scalar_one_or_none()
    task = db.execute(
        select(ReviewTask).where(ReviewTask.id == review_id).with_for_update()
    ).scalar_one()

    vol = db.get(Volume, run.volume_id) if run is not None else None
    if vol is not None:
        ensure_project_access(
            db,
            current_user,
            vol.project_id,
            ip_address=ip_address,
            resource_type="review_task",
            resource_id=task.id,
        )
    if task.status not in OPEN_REVIEW_STATUSES:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="REVIEW_ALREADY_CLOSED",
            message="该审阅单已完结，不可继续添加批注",
        )
    if current_user.role != "ADMIN" and task.assignee_id != current_user.id:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅当前指派的质控审阅员或管理员可登记缺陷批注",
        )

    cleaned_coords: list[float] | None = None
    if payload.ras_coords is not None:
        if any(not math.isfinite(float(v)) for v in payload.ras_coords):
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_RAS_COORDS",
                message="RAS 坐标必须为 3 个有效数值 [x, y, z]",
            )
        cleaned_coords = [round(float(v), 2) for v in payload.ras_coords]

    if payload.screenshot_artifact_id is not None:
        shot = db.get(Artifact, payload.screenshot_artifact_id)
        if shot is None or shot.run_id != task.run_id:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="INVALID_SCREENSHOT",
                message="指定的截图不属于该重建运行",
            )

    if task.status == "PENDING_REVIEW":
        task.status = "IN_REVIEW"
        if run is not None:
            run.review_status = "IN_REVIEW"

    comment = ReviewComment(
        id=uuid.uuid4(),
        review_task_id=task.id,
        author_id=current_user.id,
        defect_type=payload.defect_type,
        severity=payload.severity,
        ras_coords=cleaned_coords,
        content=payload.content.strip(),
        screenshot_artifact_id=payload.screenshot_artifact_id,
    )
    db.add(comment)
    record_audit_log(
        db,
        action="REVIEW_COMMENT_ADDED",
        resource_type="review_comment",
        user_id=current_user.id,
        resource_id=str(comment.id),
        detail={
            "review_task_id": str(task.id),
            "defect_type": comment.defect_type,
            "severity": comment.severity,
            "ras_coords": cleaned_coords,
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(comment)
    return _enrich_comments(db, [comment])[0]


def transfer_review_task(
    db: Session,
    *,
    review_id: uuid.UUID,
    payload: ReviewTransferRequest,
    current_user: User,
    ip_address: str | None = None,
) -> ReviewTaskRead:
    task = db.execute(
        select(ReviewTask).where(ReviewTask.id == review_id).with_for_update()
    ).scalar_one_or_none()
    if task is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="REVIEW_TASK_NOT_FOUND",
            message="未找到指定的质控审阅单",
        )
    run = db.get(PipelineRun, task.run_id)
    vol = db.get(Volume, run.volume_id) if run is not None else None
    if vol is not None:
        ensure_project_access(
            db,
            current_user,
            vol.project_id,
            ip_address=ip_address,
            resource_type="review_task",
            resource_id=task.id,
        )
    if task.status not in OPEN_REVIEW_STATUSES:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="REVIEW_ALREADY_CLOSED",
            message="仅待审阅或审阅中的任务支持转派",
        )
    if current_user.role != "ADMIN" and task.assignee_id != current_user.id:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅当前指派的质控审阅员或管理员可执行转派",
        )
    if payload.new_assignee_id == task.assignee_id:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="SAME_ASSIGNEE",
            message="新指派的审阅员与当前审阅员相同",
        )

    new_assignee = db.get(User, payload.new_assignee_id)
    if new_assignee is None or not new_assignee.is_active or new_assignee.role not in ("REVIEWER", "ADMIN"):
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_REVIEWER",
            message="目标转派用户不存在、已停用或不具备质控审阅权限",
        )

    old_assignee_id = task.assignee_id
    task.assignee_id = new_assignee.id
    reason_text = payload.reason.strip() if payload.reason and payload.reason.strip() else None
    link_path = f"/clinical-records/{task.record_id}" if task.record_id else f"/runs/{task.run_id}"
    vol_label = vol.code if vol else str(task.run_id)[:8]

    notify_users(
        db,
        user_ids=[new_assignee.id],
        ntype="REVIEW",
        title=f"收到转派质控审阅单 · {vol_label}",
        content=(
            f"{_display_user(current_user)} 已将第 {task.round_no} 轮质控审阅单转派给您。"
            + (f" 说明：{reason_text}" if reason_text else "")
        ),
        link_path=link_path,
    )
    notify_users(
        db,
        user_ids=[old_assignee_id],
        ntype="REVIEW",
        title=f"质控审阅单已移交 · {vol_label}",
        content=f"该审阅单已由 {_display_user(current_user)} 转派给 {_display_user(new_assignee)}。",
        link_path=link_path,
        exclude_user_id=current_user.id,
    )
    record_audit_log(
        db,
        action="REVIEW_TRANSFERRED",
        resource_type="review_task",
        user_id=current_user.id,
        resource_id=str(task.id),
        detail={
            "from_assignee_id": str(old_assignee_id),
            "to_assignee_id": str(new_assignee.id),
            "reason": reason_text,
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(task)
    return _enrich_review_tasks(db, [task])[0]


def decide_review_task(
    db: Session,
    *,
    review_id: uuid.UUID,
    payload: ReviewDecisionRequest,
    current_user: User,
    ip_address: str | None = None,
) -> ReviewTaskRead:
    """Approve (with strict SoD enforcement) or request rework (mandatory decision_note)."""
    task_ref = db.get(ReviewTask, review_id)
    if task_ref is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="REVIEW_TASK_NOT_FOUND",
            message="未找到指定的质控审阅单",
        )
    # Lock PipelineRun first, then ReviewTask.
    run = db.execute(
        select(PipelineRun).where(PipelineRun.id == task_ref.run_id).with_for_update()
    ).scalar_one_or_none()
    task = db.execute(
        select(ReviewTask).where(ReviewTask.id == review_id).with_for_update()
    ).scalar_one()
    if run is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到关联的重建运行记录",
        )
    vol = db.get(Volume, run.volume_id)
    if vol is not None:
        ensure_project_access(
            db,
            current_user,
            vol.project_id,
            ip_address=ip_address,
            resource_type="review_task",
            resource_id=task.id,
        )

    if current_user.role == "CLINICIAN":
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="需求发起方无权执行质控审阅签收或打回",
        )

    # Check SoD BEFORE rejecting non-reviewer executor on self-approval so self-review always surfaces 409 SOD_VIOLATION.
    sod_admin_override = False
    if payload.decision == "APPROVED" and current_user.id == run.triggered_by:
        if current_user.role != "ADMIN":
            with Session(bind=db.get_bind(), autoflush=False, autocommit=False) as audit_db:
                record_audit_log(
                    audit_db,
                    action="REVIEW_SOD_VIOLATION",
                    resource_type="review_task",
                    user_id=current_user.id,
                    resource_id=str(task.id),
                    detail={"run_id": str(run.id), "role": current_user.role},
                    ip_address=ip_address,
                )
                audit_db.commit()
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="SOD_VIOLATION",
                message="违反制审分离（SoD）红线：重建任务执行人不得自行签收定稿",
                detail={"run_id": str(run.id), "triggered_by": str(run.triggered_by)},
            )
        sod_admin_override = True

    if current_user.role not in ("ADMIN", "REVIEWER"):
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅质控审阅员（REVIEWER）或管理员可提交审阅决定",
        )
    if task.status not in OPEN_REVIEW_STATUSES:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="REVIEW_ALREADY_CLOSED",
            message="该审阅单已完结，不可重复提交决定",
        )
    if current_user.role != "ADMIN" and task.assignee_id != current_user.id:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅当前指派的质控审阅员或管理员可提交决定（审阅单可能已转派）",
        )

    note = payload.decision_note.strip() if payload.decision_note and payload.decision_note.strip() else None
    if payload.decision == "REWORK_REQUIRED" and not note:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="DECISION_NOTE_REQUIRED",
            message="打回返工时必须填写明确的返工原因与整改意见",
        )

    now = datetime.now(UTC)
    task.status = payload.decision
    task.decision_note = note
    task.reviewed_by = current_user.id
    task.reviewed_at = now
    run.review_status = payload.decision

    record: ClinicalRecord | None = None
    if task.record_id is not None:
        record = db.execute(
            select(ClinicalRecord)
            .where(ClinicalRecord.id == task.record_id, ClinicalRecord.deleted_at.is_(None))
            .with_for_update()
        ).scalar_one_or_none()
    if record is not None:
        if payload.decision == "APPROVED":
            record.status = "APPROVED"
            record.primary_run_id = run.id
            record.updated_at = now
        elif payload.decision == "REWORK_REQUIRED" and record.status not in ("APPROVED", "DELIVERED", "CLOSED"):
            record.status = "RECONSTRUCTING"
            record.updated_at = now

    vol_label = vol.code if vol else str(run.id)[:8]
    if payload.decision == "APPROVED":
        link_path = f"/clinical-records/{record.id}" if record else f"/runs/{run.id}"
        recipients = [run.triggered_by, task.submitted_by]
        if record is not None:
            recipients.append(record.requester_id)
        notify_users(
            db,
            user_ids=recipients,
            ntype="REVIEW",
            title=f"质控签收定稿 · {vol_label}",
            content=(
                f"{_display_user(current_user)} 已签收通过 Run {str(run.id)[:8]}（第 {task.round_no} 轮）。"
                + (f" 签核意见：{note}" if note else "")
            ),
            link_path=link_path,
            exclude_user_id=current_user.id,
        )
        record_audit_log(
            db,
            action="REVIEW_APPROVED",
            resource_type="review_task",
            user_id=current_user.id,
            resource_id=str(task.id),
            detail={
                "run_id": str(run.id),
                "record_id": str(record.id) if record else None,
                "round_no": task.round_no,
                "sod_admin_override": sod_admin_override,
                "decision_note": note,
            },
            ip_address=ip_address,
        )
    else:
        notify_users(
            db,
            user_ids=[run.triggered_by, task.submitted_by],
            ntype="REVIEW",
            title=f"质控审阅打回返工 · {vol_label}",
            content=f"{_display_user(current_user)} 打回第 {task.round_no} 轮审阅，原因：{note}",
            link_path=f"/runs/{run.id}",
            exclude_user_id=current_user.id,
        )
        record_audit_log(
            db,
            action="REVIEW_REWORK_REQUIRED",
            resource_type="review_task",
            user_id=current_user.id,
            resource_id=str(task.id),
            detail={
                "run_id": str(run.id),
                "record_id": str(record.id) if record else None,
                "round_no": task.round_no,
                "decision_note": note,
            },
            ip_address=ip_address,
        )

    db.commit()
    db.refresh(task)
    return _enrich_review_tasks(db, [task])[0]
