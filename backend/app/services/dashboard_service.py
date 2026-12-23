"""Role-aware clinical dashboard summary and 2x2 ECharts analytics aggregation service.

All statistical counters, category groupings, daily trends, status distributions, and
operator-level cache metrics are pushed down to PostgreSQL SQL aggregations (GROUP BY /
FILTER / date_trunc) to avoid loading unbounded ORM rows into Python memory.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import Float, and_, case, cast, func, literal, select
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

_SLA_TERMINAL_STATUSES = ("APPROVED", "DELIVERED", "CLOSED")
_TERMINAL_RUN_STATUSES = ("SUCCEEDED", "FAILED", "CANCELLED")
_ACTIVE_RUN_STATUSES = ("QUEUED", "RUNNING", "CANCELLING")
_DEFAULT_SAVED_MS_PER_HIT = 1500.0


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


def _pending_record_condition(role: str):
    if role in ("ADMIN", "RESEARCHER"):
        return ClinicalRecord.status.in_(("REQUESTED", "IMAGING_READY", "RECONSTRUCTING"))
    if role == "REVIEWER":
        return ClinicalRecord.status.in_(("IN_REVIEW", "IMAGING_READY", "REQUESTED"))
    return ClinicalRecord.status.notin_(("CLOSED", "DELIVERED"))


def get_dashboard_summary(
    db: Session,
    *,
    current_user: User,
    project_id: uuid.UUID | None = None,
    ip_address: str | None = None,
) -> DashboardSummaryRead:
    vol_filters = _scope_volume_filters(db, current_user, project_id, ip_address=ip_address)
    rec_filters = _scope_record_filters(current_user, project_id)

    accessible_volumes = int(
        db.execute(select(func.count(Volume.id)).where(*vol_filters)).scalar_one()
    )
    visible_vol_ids = select(Volume.id).where(*vol_filters)
    run_base = [PipelineRun.deleted_at.is_(None), PipelineRun.volume_id.in_(visible_vol_ids)]
    visible_run_ids = select(PipelineRun.id).where(*run_base)

    # 1. Run KPI aggregation in a single SQL query
    run_agg = db.execute(
        select(
            func.count(PipelineRun.id),
            func.count(PipelineRun.id).filter(PipelineRun.status.in_(_TERMINAL_RUN_STATUSES)),
            func.count(PipelineRun.id).filter(PipelineRun.status == "SUCCEEDED"),
            func.count(PipelineRun.id).filter(PipelineRun.status.in_(_ACTIVE_RUN_STATUSES)),
        ).where(*run_base)
    ).one()
    total_runs = int(run_agg[0] or 0)
    terminal_runs_count = int(run_agg[1] or 0)
    succeeded_runs_count = int(run_agg[2] or 0)
    active_runs_count = int(run_agg[3] or 0)
    run_success_rate = (
        round((succeeded_runs_count / terminal_runs_count) * 100, 1)
        if terminal_runs_count > 0
        else 0.0
    )

    # 2. Node cache hit rate via SQL subquery
    avg_cache_hit_rate = 0.0
    if total_runs > 0:
        node_stats = db.execute(
            select(
                func.count(NodeExecution.id),
                func.count(NodeExecution.id).filter(NodeExecution.cache_hit.is_(True)),
            ).where(
                NodeExecution.run_id.in_(visible_run_ids),
                NodeExecution.status == "SUCCEEDED",
            )
        ).one()
        total_ok, total_hits = int(node_stats[0] or 0), int(node_stats[1] or 0)
        if total_ok > 0:
            avg_cache_hit_rate = round((total_hits / total_ok) * 100, 1)

    # 3. Record KPI & SLA overdue aggregation in a single SQL query
    now = datetime.now(UTC)
    sla_hours = get_urgent_sla_hours(db)
    sla_cutoff = now - timedelta(hours=sla_hours)
    overdue_cond = and_(
        ClinicalRecord.priority == "URGENT",
        ClinicalRecord.status.notin_(_SLA_TERMINAL_STATUSES),
        ClinicalRecord.created_at < sla_cutoff,
    )
    pending_rec_cond = _pending_record_condition(current_user.role)

    rec_agg = db.execute(
        select(
            func.count(ClinicalRecord.id),
            func.count(ClinicalRecord.id).filter(overdue_cond),
            func.count(ClinicalRecord.id).filter(pending_rec_cond),
        ).where(*rec_filters)
    ).one()
    total_records = int(rec_agg[0] or 0)
    urgent_overdue_count = int(rec_agg[1] or 0)
    pending_records_count = int(rec_agg[2] or 0)

    # 4. Bounded top-N todo candidates (urgent + SLA overdue first)
    todos: list[DashboardTodoItem] = []
    if pending_records_count > 0:
        pending_records = list(
            db.execute(
                select(ClinicalRecord)
                .where(*rec_filters, pending_rec_cond)
                .order_by(
                    case((overdue_cond, 0), else_=1),
                    case((ClinicalRecord.priority == "URGENT", 0), else_=1),
                    ClinicalRecord.created_at.desc(),
                )
                .limit(10)
            )
            .scalars()
            .all()
        )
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
        deid_filter = [*vol_filters, Volume.status == "PENDING_DEID_REVIEW"]
        deid_total = int(db.execute(select(func.count(Volume.id)).where(*deid_filter)).scalar_one())
        extra_pending += deid_total
        if deid_total > 0:
            deid_vols = list(
                db.execute(
                    select(Volume)
                    .where(*deid_filter)
                    .order_by(Volume.created_at.desc())
                    .limit(5)
                )
                .scalars()
                .all()
            )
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

    if current_user.role in ("ADMIN", "REVIEWER") and total_runs > 0:
        rev_filters = [
            ReviewTask.run_id.in_(visible_run_ids),
            ReviewTask.status.in_(("PENDING_REVIEW", "IN_REVIEW")),
        ]
        if current_user.role == "REVIEWER":
            rev_filters.append(ReviewTask.assignee_id == current_user.id)
        review_total = int(
            db.execute(select(func.count(ReviewTask.id)).where(*rev_filters)).scalar_one()
        )
        extra_pending += review_total
        if review_total > 0:
            open_reviews = list(
                db.execute(
                    select(ReviewTask)
                    .where(*rev_filters)
                    .order_by(ReviewTask.created_at.desc())
                    .limit(5)
                )
                .scalars()
                .all()
            )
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
                        link_path=(
                            f"/clinical-records/{rv.record_id}"
                            if rv.record_id
                            else f"/runs/{rv.run_id}"
                        ),
                        created_at=rv.created_at,
                    )
                )

    if current_user.role in ("ADMIN", "RESEARCHER") and active_runs_count > 0:
        active_runs = list(
            db.execute(
                select(PipelineRun)
                .where(*run_base, PipelineRun.status.in_(_ACTIVE_RUN_STATUSES))
                .order_by(PipelineRun.created_at.desc())
                .limit(5)
            )
            .scalars()
            .all()
        )
        for run in active_runs:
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
        pending_records_count
        + extra_pending
        + (active_runs_count if current_user.role in ("ADMIN", "RESEARCHER") else 0)
    )

    # 5. Recent 6 runs with volume code via SQL JOIN
    recent_rows = db.execute(
        select(
            PipelineRun.id,
            PipelineRun.volume_id,
            Volume.code,
            PipelineRun.status,
            PipelineRun.progress,
            PipelineRun.created_at,
        )
        .join(Volume, Volume.id == PipelineRun.volume_id)
        .where(*run_base)
        .order_by(PipelineRun.created_at.desc())
        .limit(6)
    ).all()
    recent_runs = [
        {
            "id": str(row[0]),
            "volume_id": str(row[1]),
            "volume_code": row[2] or str(row[1])[:8],
            "status": row[3],
            "progress": row[4],
            "created_at": row[5].isoformat(),
        }
        for row in recent_rows
    ]

    return DashboardSummaryRead(
        role=current_user.role,
        project_id=project_id,
        accessible_volumes=accessible_volumes,
        pending_tasks_count=pending_tasks_count,
        run_success_rate=run_success_rate,
        avg_cache_hit_rate=avg_cache_hit_rate,
        total_runs=total_runs,
        total_records=total_records,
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

    visible_vol_ids = select(Volume.id).where(*vol_filters)
    run_base = [PipelineRun.deleted_at.is_(None), PipelineRun.volume_id.in_(visible_vol_ids)]
    visible_run_ids = select(PipelineRun.id).where(*run_base)

    # 1. Category distribution via SQL GROUP BY (records first, volumes fallback)
    rec_total = int(
        db.execute(select(func.count(ClinicalRecord.id)).where(*rec_filters)).scalar_one()
    )
    if rec_total > 0:
        cat_label = func.coalesce(
            ClinicalCategory.name,
            func.nullif(ClinicalRecord.anatomy_region, ""),
            literal("未分类"),
        ).label("label")
        cat_rows = db.execute(
            select(cat_label, func.count(ClinicalRecord.id).label("cnt"))
            .select_from(ClinicalRecord)
            .outerjoin(ClinicalCategory, ClinicalRecord.category_id == ClinicalCategory.id)
            .where(*rec_filters)
            .group_by(cat_label)
            .order_by(func.count(ClinicalRecord.id).desc(), cat_label.asc())
        ).all()
    else:
        cat_label = func.coalesce(
            ClinicalCategory.name,
            func.nullif(Volume.anatomy_region, ""),
            literal("通用 CT"),
        ).label("label")
        cat_rows = db.execute(
            select(cat_label, func.count(Volume.id).label("cnt"))
            .select_from(Volume)
            .outerjoin(ClinicalCategory, Volume.category_id == ClinicalCategory.id)
            .where(*vol_filters)
            .group_by(cat_label)
            .order_by(func.count(Volume.id).desc(), cat_label.asc())
        ).all()

    category_distribution = [
        CategoryStatItem(name=str(label), count=int(cnt)) for label, cnt in cat_rows
    ]

    # 2. Daily trend over the last N UTC days via SQL date_trunc + GROUP BY
    today = datetime.now(UTC).date()
    start_date = today - timedelta(days=days_clamped - 1)
    window_start = datetime(start_date.year, start_date.month, start_date.day, tzinfo=UTC)
    date_keys = [(start_date + timedelta(days=i)).isoformat() for i in range(days_clamped)]

    vol_day = func.date_trunc("day", func.timezone("UTC", Volume.created_at)).label("day")
    vol_by_day = {
        row[0].date().isoformat(): int(row[1])
        for row in db.execute(
            select(vol_day, func.count(Volume.id))
            .where(*vol_filters, Volume.created_at >= window_start)
            .group_by(vol_day)
        ).all()
        if row[0] is not None
    }

    run_day = func.date_trunc("day", func.timezone("UTC", PipelineRun.created_at)).label("day")
    run_by_day: dict[str, int] = {}
    ok_run_by_day: dict[str, int] = {}
    for day_ts, total_cnt, ok_cnt in db.execute(
        select(
            run_day,
            func.count(PipelineRun.id),
            func.count(PipelineRun.id).filter(PipelineRun.status == "SUCCEEDED"),
        )
        .where(*run_base, PipelineRun.created_at >= window_start)
        .group_by(run_day)
    ).all():
        if day_ts is not None:
            key = day_ts.date().isoformat()
            run_by_day[key] = int(total_cnt)
            ok_run_by_day[key] = int(ok_cnt)

    daily_trend = [
        DailyTrendPoint(
            date=d,
            volumes=vol_by_day.get(d, 0),
            runs=run_by_day.get(d, 0),
            succeeded_runs=ok_run_by_day.get(d, 0),
        )
        for d in date_keys
    ]

    # 3. Record & Run status distributions via SQL GROUP BY
    rec_status_rows = (
        db.execute(
            select(ClinicalRecord.status, func.count(ClinicalRecord.id))
            .where(*rec_filters)
            .group_by(ClinicalRecord.status)
            .order_by(ClinicalRecord.status.asc())
        ).all()
        if rec_total > 0
        else []
    )
    run_status_rows = db.execute(
        select(PipelineRun.status, func.count(PipelineRun.id))
        .where(*run_base)
        .group_by(PipelineRun.status)
        .order_by(PipelineRun.status.asc())
    ).all()

    record_statuses = [StatusCountItem(status=str(s), count=int(c)) for s, c in rec_status_rows]
    run_statuses = [StatusCountItem(status=str(s), count=int(c)) for s, c in run_status_rows]

    # 4. Operator-level cache hits & estimated saved seconds via SQL GROUP BY
    duration_ms_expr = case(
        (
            and_(
                NodeExecution.started_at.is_not(None),
                NodeExecution.finished_at.is_not(None),
            ),
            func.greatest(
                func.extract("epoch", NodeExecution.finished_at - NodeExecution.started_at)
                * 1000.0,
                0.0,
            ),
        ),
        (
            func.jsonb_typeof(NodeExecution.metrics["duration_ms"]) == "number",
            cast(NodeExecution.metrics["duration_ms"].astext, Float),
        ),
        else_=None,
    )

    op_rows = db.execute(
        select(
            NodeExecution.operator_id,
            func.count(NodeExecution.id).filter(NodeExecution.cache_hit.is_(True)).label("hits"),
            func.count(NodeExecution.id)
            .filter(NodeExecution.cache_hit.is_(False))
            .label("computed"),
            func.avg(
                case((NodeExecution.cache_hit.is_(False), duration_ms_expr), else_=None)
            ).label("avg_ms"),
        )
        .where(
            NodeExecution.run_id.in_(visible_run_ids),
            NodeExecution.status == "SUCCEEDED",
        )
        .group_by(NodeExecution.operator_id)
        .order_by(NodeExecution.operator_id.asc())
    ).all()

    cache_hit_nodes = 0
    computed_nodes = 0
    estimated_saved_seconds = 0.0
    by_operator: list[OperatorCacheStatItem] = []

    for op_id, hits_raw, comp_raw, avg_ms_raw in op_rows:
        hits = int(hits_raw or 0)
        comp = int(comp_raw or 0)
        cache_hit_nodes += hits
        computed_nodes += comp
        if hits > 0:
            avg_ms = float(avg_ms_raw) if avg_ms_raw is not None else _DEFAULT_SAVED_MS_PER_HIT
            estimated_saved_seconds += (hits * avg_ms) / 1000.0
        by_operator.append(
            OperatorCacheStatItem(
                operator_id=str(op_id),
                cache_hits=hits,
                computed=comp,
            )
        )

    total_ok_nodes = cache_hit_nodes + computed_nodes
    cache_hit_rate = round((cache_hit_nodes / total_ok_nodes) * 100, 1) if total_ok_nodes else 0.0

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
