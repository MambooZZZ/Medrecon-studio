"""Role-aware clinical dashboard summary and 2x2 ECharts analytics aggregation service."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.clinical import ClinicalCategory, ClinicalRecord
from app.models.governance import ReviewTask
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.clinical import (
    CategoryStatItem,
    DailyTrendPoint,
    DashboardAnalyticsRead,
    DashboardSummaryRead,
    DashboardTodoItem,
    OperatorCacheStatItem,
    StatusCountItem,
)
from app.services.clinical_record_service import is_record_sla_overdue
from app.services.project_service import ensure_project_access, visible_project_condition
from app.services.setting_service import get_urgent_sla_hours


def _scope_volume_filters(
    db: Session,
    current_user: User,
    project_id: uuid.UUID | None,
    ip_address: str | None = None,
) -> list:
    filters = [Volume.deleted_at.is_(None)]
    if project_id is not None:
        ensure_project_access(
            db,
            current_user,
            project_id,
            ip_address=ip_address,
            resource_type="dashboard",
            resource_id=project_id,
        )
        filters.append(Volume.project_id == project_id)
    else:
        vis = visible_project_condition(current_user, Volume.project_id)
        if vis is not None:
            filters.append(vis)
    return filters


def _scope_record_filters(current_user: User, project_id: uuid.UUID | None) -> list:
    filters = [ClinicalRecord.deleted_at.is_(None)]
    if project_id is not None:
        filters.append(ClinicalRecord.project_id == project_id)
    else:
        vis = visible_project_condition(current_user, ClinicalRecord.project_id)
        if vis is not None:
            filters.append(vis)
    return filters


def get_dashboard_summary(
    db: Session,
    *,
    current_user: User,
    project_id: uuid.UUID | None = None,
    ip_address: str | None = None,
) -> DashboardSummaryRead:
    vol_filters = _scope_volume_filters(db, current_user, project_id, ip_address=ip_address)
    rec_filters = _scope_record_filters(current_user, project_id)

    accessible_volumes = int(db.execute(select(func.count(Volume.id)).where(*vol_filters)).scalar_one())
    visible_vol_ids = select(Volume.id).where(*vol_filters)

    runs = list(
        db.execute(
            select(PipelineRun)
            .where(PipelineRun.deleted_at.is_(None), PipelineRun.volume_id.in_(visible_vol_ids))
            .order_by(PipelineRun.created_at.desc())
        )
        .scalars()
        .all()
    )
    total_runs = len(runs)
    terminal_runs = [r for r in runs if r.status in ("SUCCEEDED", "FAILED", "CANCELLED")]
    succeeded_runs = sum(1 for r in terminal_runs if r.status == "SUCCEEDED")
    run_success_rate = round((succeeded_runs / len(terminal_runs)) * 100, 1) if terminal_runs else 0.0

    run_ids = [r.id for r in runs]
    avg_cache_hit_rate = 0.0
    if run_ids:
        node_stats = db.execute(
            select(
                func.count(NodeExecution.id),
                func.count(NodeExecution.id).filter(NodeExecution.cache_hit.is_(True)),
            ).where(
                NodeExecution.run_id.in_(run_ids),
                NodeExecution.status == "SUCCEEDED",
            )
        ).one()
        total_ok, total_hits = int(node_stats[0] or 0), int(node_stats[1] or 0)
        if total_ok > 0:
            avg_cache_hit_rate = round((total_hits / total_ok) * 100, 1)

    records = list(
        db.execute(
            select(ClinicalRecord)
            .where(*rec_filters)
            .order_by(ClinicalRecord.created_at.desc())
        )
        .scalars()
        .all()
    )
    now = datetime.now(UTC)
    sla_hours = get_urgent_sla_hours(db)
    urgent_overdue_count = sum(1 for r in records if is_record_sla_overdue(r, now=now, sla_hours=sla_hours))

    # Build role-tailored todo items (urgent + SLA overdue first)
    todos: list[DashboardTodoItem] = []
    if current_user.role in ("ADMIN", "RESEARCHER"):
        pending_records = [
            r for r in records if r.status in ("REQUESTED", "IMAGING_READY", "RECONSTRUCTING")
        ]
    elif current_user.role == "REVIEWER":
        pending_records = [
            r for r in records if r.status in ("IN_REVIEW", "IMAGING_READY", "REQUESTED")
        ]
    else:  # CLINICIAN
        pending_records = [
            r for r in records if r.status not in ("CLOSED", "DELIVERED")
        ]

    for r in pending_records:
        overdue = is_record_sla_overdue(r, now=now, sla_hours=sla_hours)
        todos.append(
            DashboardTodoItem(
                id=str(r.id),
                kind="clinical_record",
                title=f"{r.record_no} · {r.anatomy_region}",
                subtitle=r.clinical_purpose,
                priority=r.priority,
                status=r.status,
                sla_overdue=overdue,
                link_path=f"/clinical-records/{r.id}",
                created_at=r.created_at,
            )
        )

    extra_pending = 0
    if current_user.role in ("ADMIN", "RESEARCHER"):
        deid_vols = list(
            db.execute(
                select(Volume)
                .where(*vol_filters, Volume.status == "PENDING_DEID_REVIEW")
                .order_by(Volume.created_at.desc())
                .limit(5)
            )
            .scalars()
            .all()
        )
        extra_pending += len(deid_vols)
        for dv in deid_vols:
            todos.append(
                DashboardTodoItem(
                    id=str(dv.id),
                    kind="volume_deid",
                    title=f"门禁一待复核 · {dv.code}",
                    subtitle="DICOM 脱敏报告待确认放行",
                    priority=dv.priority,
                    status=dv.status,
                    sla_overdue=False,
                    link_path=f"/volumes/{dv.id}",
                    created_at=dv.created_at,
                )
            )

    if current_user.role in ("ADMIN", "REVIEWER") and run_ids:
        rev_filters = [
            ReviewTask.run_id.in_(run_ids),
            ReviewTask.status.in_(("PENDING_REVIEW", "IN_REVIEW")),
        ]
        if current_user.role == "REVIEWER":
            rev_filters.append(ReviewTask.assignee_id == current_user.id)
        open_reviews = list(
            db.execute(
                select(ReviewTask).where(*rev_filters).order_by(ReviewTask.created_at.desc()).limit(5)
            )
            .scalars()
            .all()
        )
        extra_pending += len(open_reviews)
        for rv in open_reviews:
            todos.append(
                DashboardTodoItem(
                    id=str(rv.id),
                    kind="review_task",
                    title=f"门禁二待审阅（第 {rv.round_no} 轮）· Run {str(rv.run_id)[:8]}",
                    subtitle="请核验 2D/3D 重建并登记批注或签收",
                    priority="NORMAL",
                    status=rv.status,
                    sla_overdue=False,
                    link_path=f"/clinical-records/{rv.record_id}" if rv.record_id else f"/runs/{rv.run_id}",
                    created_at=rv.created_at,
                )
            )

    active_runs = [r for r in runs if r.status in ("QUEUED", "RUNNING", "CANCELLING")]
    if current_user.role in ("ADMIN", "RESEARCHER"):
        for run in active_runs[:5]:
            todos.append(
                DashboardTodoItem(
                    id=str(run.id),
                    kind="run",
                    title=f"运行任务 {str(run.id)[:8]}",
                    subtitle=f"当前进度 {int((run.progress or 0) * 100)}%",
                    priority="NORMAL",
                    status=run.status,
                    sla_overdue=False,
                    link_path=f"/runs/{run.id}",
                    created_at=run.created_at,
                )
            )

    todos.sort(
        key=lambda t: (
            0 if t.sla_overdue else 1,
            0 if t.priority == "URGENT" else 1,
            -t.created_at.timestamp(),
        )
    )
    pending_tasks_count = (
        len(pending_records)
        + extra_pending
        + (len(active_runs) if current_user.role in ("ADMIN", "RESEARCHER") else 0)
    )

    vol_code_map = {
        v.id: v.code
        for v in db.execute(select(Volume.id, Volume.code).where(*vol_filters)).all()
    }
    recent_runs = [
        {
            "id": str(r.id),
            "volume_id": str(r.volume_id),
            "volume_code": vol_code_map.get(r.volume_id, str(r.volume_id)[:8]),
            "status": r.status,
            "progress": r.progress,
            "created_at": r.created_at.isoformat(),
        }
        for r in runs[:6]
    ]

    return DashboardSummaryRead(
        role=current_user.role,
        project_id=project_id,
        accessible_volumes=accessible_volumes,
        pending_tasks_count=pending_tasks_count,
        run_success_rate=run_success_rate,
        avg_cache_hit_rate=avg_cache_hit_rate,
        total_runs=total_runs,
        total_records=len(records),
        urgent_overdue_count=urgent_overdue_count,
        todos=todos[:10],
        recent_runs=recent_runs,
    )


def get_dashboard_analytics(
    db: Session,
    *,
    current_user: User,
    project_id: uuid.UUID | None = None,
    days: int = 14,
    ip_address: str | None = None,
) -> DashboardAnalyticsRead:
    days_clamped = max(7, min(days, 30))
    vol_filters = _scope_volume_filters(db, current_user, project_id, ip_address=ip_address)
    rec_filters = _scope_record_filters(current_user, project_id)

    volumes = list(db.execute(select(Volume).where(*vol_filters)).scalars().all())
    visible_vol_ids = {v.id for v in volumes}
    records = list(db.execute(select(ClinicalRecord).where(*rec_filters)).scalars().all())
    runs = (
        list(
            db.execute(
                select(PipelineRun).where(
                    PipelineRun.deleted_at.is_(None),
                    PipelineRun.volume_id.in_(visible_vol_ids),
                )
            )
            .scalars()
            .all()
        )
        if visible_vol_ids
        else []
    )

    # 1. Category distribution (records + volumes fallback)
    cat_names = dict(db.execute(select(ClinicalCategory.id, ClinicalCategory.name)).all())
    cat_counts: dict[str, int] = defaultdict(int)
    if records:
        for r in records:
            label = cat_names.get(r.category_id, r.anatomy_region or "未分类") if r.category_id else (r.anatomy_region or "未分类")
            cat_counts[label] += 1
    else:
        for v in volumes:
            label = cat_names.get(v.category_id, v.anatomy_region or "通用 CT") if v.category_id else (v.anatomy_region or "通用 CT")
            cat_counts[label] += 1

    category_distribution = [
        CategoryStatItem(name=k, count=v)
        for k, v in sorted(cat_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]

    # 2. Daily trend over the last N days
    today = datetime.now(UTC).date()
    date_keys = [(today - timedelta(days=i)).isoformat() for i in range(days_clamped - 1, -1, -1)]
    vol_by_day: dict[str, int] = defaultdict(int)
    run_by_day: dict[str, int] = defaultdict(int)
    ok_run_by_day: dict[str, int] = defaultdict(int)
    for v in volumes:
        d = v.created_at.astimezone(UTC).date().isoformat()
        vol_by_day[d] += 1
    for r in runs:
        d = r.created_at.astimezone(UTC).date().isoformat()
        run_by_day[d] += 1
        if r.status == "SUCCEEDED":
            ok_run_by_day[d] += 1

    daily_trend = [
        DailyTrendPoint(
            date=d,
            volumes=vol_by_day.get(d, 0),
            runs=run_by_day.get(d, 0),
            succeeded_runs=ok_run_by_day.get(d, 0),
        )
        for d in date_keys
    ]

    # 3. Record & Run status distribution
    rec_status_counts: dict[str, int] = defaultdict(int)
    for r in records:
        rec_status_counts[r.status] += 1
    run_status_counts: dict[str, int] = defaultdict(int)
    for r in runs:
        run_status_counts[r.status] += 1

    record_statuses = [
        StatusCountItem(status=k, count=v) for k, v in sorted(rec_status_counts.items())
    ]
    run_statuses = [
        StatusCountItem(status=k, count=v) for k, v in sorted(run_status_counts.items())
    ]

    # 4. Cache hit rate & estimated saved time
    run_ids = [r.id for r in runs]
    cache_hit_nodes = 0
    computed_nodes = 0
    estimated_saved_seconds = 0.0
    op_hits: dict[str, int] = defaultdict(int)
    op_computed: dict[str, int] = defaultdict(int)
    op_durations_ms: dict[str, list[float]] = defaultdict(list)

    if run_ids:
        nodes = list(
            db.execute(
                select(NodeExecution).where(
                    NodeExecution.run_id.in_(run_ids),
                    NodeExecution.status == "SUCCEEDED",
                )
            )
            .scalars()
            .all()
        )
        for n in nodes:
            if n.cache_hit:
                cache_hit_nodes += 1
                op_hits[n.operator_id] += 1
            else:
                computed_nodes += 1
                op_computed[n.operator_id] += 1
                if n.started_at and n.finished_at:
                    dur_ms = max((n.finished_at - n.started_at).total_seconds() * 1000.0, 0.0)
                    op_durations_ms[n.operator_id].append(dur_ms)
                elif isinstance(n.metrics, dict) and n.metrics.get("duration_ms") is not None:
                    op_durations_ms[n.operator_id].append(float(n.metrics["duration_ms"]))

        for op_id, hits in op_hits.items():
            durs = op_durations_ms.get(op_id)
            avg_ms = (sum(durs) / len(durs)) if durs else 1500.0
            estimated_saved_seconds += (hits * avg_ms) / 1000.0

    total_ok_nodes = cache_hit_nodes + computed_nodes
    cache_hit_rate = round((cache_hit_nodes / total_ok_nodes) * 100, 1) if total_ok_nodes else 0.0
    all_ops = sorted(set(op_hits.keys()) | set(op_computed.keys()))
    by_operator = [
        OperatorCacheStatItem(
            operator_id=op_id,
            cache_hits=op_hits.get(op_id, 0),
            computed=op_computed.get(op_id, 0),
        )
        for op_id in all_ops
    ]

    return DashboardAnalyticsRead(
        project_id=project_id,
        days=days_clamped,
        category_distribution=category_distribution,
        daily_trend=daily_trend,
        record_statuses=record_statuses,
        run_statuses=run_statuses,
        cache_hit_nodes=cache_hit_nodes,
        computed_nodes=computed_nodes,
        cache_hit_rate=cache_hit_rate,
        estimated_saved_seconds=round(estimated_saved_seconds, 1),
        by_operator=by_operator,
    )
