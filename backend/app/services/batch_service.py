"""Batch reconstruction service (1 template x N volumes, reusing existing DAG scheduler & queues)."""

from __future__ import annotations

import uuid
from collections import defaultdict

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import get_logger
from app.models.clinical import Project
from app.models.governance import Batch
from app.models.pipeline import NodeExecution, PipelineRun, PipelineTemplate
from app.models.user import User
from app.models.volume import Volume
from app.schemas.governance import (
    BatchCreate,
    BatchDetailRead,
    BatchRead,
    BatchRerunFailedResponse,
    BatchRunItemRead,
)
from app.services.audit_service import record_audit_log
from app.services.dag_compiler import compile_and_validate_dag
from app.services.project_service import (
    ensure_project_access,
    get_or_create_default_project,
    visible_project_condition,
)

logger = get_logger(__name__)


def _assemble_batch_summaries(db: Session, batches: list[Batch]) -> list[BatchRead]:
    if not batches:
        return []
    batch_ids = [b.id for b in batches]
    proj_ids = {b.project_id for b in batches}
    tmpl_ids = {b.template_id for b in batches if b.template_id is not None}
    user_ids = {b.created_by for b in batches}

    proj_map = dict(db.execute(select(Project.id, Project.name).where(Project.id.in_(proj_ids))).all())
    tmpl_map = (
        {
            t.id: f"{t.name} (v{t.version})"
            for t in db.execute(select(PipelineTemplate).where(PipelineTemplate.id.in_(tmpl_ids))).scalars().all()
        }
        if tmpl_ids
        else {}
    )
    user_map = {
        u.id: (u.display_name or u.username)
        for u in db.execute(select(User).where(User.id.in_(user_ids))).scalars().all()
    }

    runs = list(
        db.execute(
            select(PipelineRun).where(
                PipelineRun.batch_id.in_(batch_ids),
                PipelineRun.deleted_at.is_(None),
            )
        )
        .scalars()
        .all()
    )
    runs_by_batch: dict[uuid.UUID, list[PipelineRun]] = defaultdict(list)
    run_ids: list[uuid.UUID] = []
    for r in runs:
        if r.batch_id is not None:
            runs_by_batch[r.batch_id].append(r)
            run_ids.append(r.id)

    node_stats: dict[uuid.UUID, tuple[int, int]] = {}
    if run_ids:
        rows = db.execute(
            select(
                NodeExecution.run_id,
                func.count(NodeExecution.id),
                func.count(NodeExecution.id).filter(NodeExecution.cache_hit.is_(True)),
            )
            .where(NodeExecution.run_id.in_(run_ids))
            .group_by(NodeExecution.run_id)
        ).all()
        for rid, total_n, hit_n in rows:
            node_stats[rid] = (int(total_n or 0), int(hit_n or 0))

    out: list[BatchRead] = []
    for b in batches:
        b_runs = runs_by_batch.get(b.id, [])
        succ = sum(1 for r in b_runs if r.status == "SUCCEEDED")
        fail = sum(1 for r in b_runs if r.status == "FAILED")
        canc = sum(1 for r in b_runs if r.status == "CANCELLED")
        running = sum(1 for r in b_runs if r.status in ("QUEUED", "RUNNING", "CANCELLING"))
        total_n = sum(node_stats.get(r.id, (0, 0))[0] for r in b_runs)
        hit_n = sum(node_stats.get(r.id, (0, 0))[1] for r in b_runs)
        out.append(
            BatchRead(
                id=b.id,
                project_id=b.project_id,
                project_name=proj_map.get(b.project_id),
                template_id=b.template_id,
                template_name=tmpl_map.get(b.template_id) if b.template_id else None,
                name=b.name,
                total_count=len(b_runs) or b.total_count,
                succeeded_count=succ,
                failed_count=fail,
                running_count=running,
                cancelled_count=canc,
                cache_hit_nodes=hit_n,
                total_nodes=total_n,
                created_by=b.created_by,
                created_by_name=user_map.get(b.created_by),
                created_at=b.created_at,
            )
        )
    return out


def list_batches(
    db: Session,
    *,
    current_user: User,
    project_id: uuid.UUID | None = None,
    page: int = 1,
    size: int = 20,
    ip_address: str | None = None,
) -> tuple[list[BatchRead], int]:
    filters = []
    if project_id is not None:
        ensure_project_access(
            db,
            current_user,
            project_id,
            ip_address=ip_address,
            resource_type="batch_list",
            resource_id=project_id,
        )
        filters.append(Batch.project_id == project_id)
    else:
        vis = visible_project_condition(current_user, Batch.project_id)
        if vis is not None:
            filters.append(vis)

    total = int(db.execute(select(func.count(Batch.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(Batch)
            .where(*filters)
            .order_by(Batch.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return _assemble_batch_summaries(db, rows), total


def create_batch(
    db: Session,
    *,
    payload: BatchCreate,
    current_user: User,
    ip_address: str | None = None,
) -> BatchDetailRead:
    unique_vol_ids = list(dict.fromkeys(payload.volume_ids))
    tmpl = db.get(PipelineTemplate, payload.template_id)
    if tmpl is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="TEMPLATE_NOT_FOUND",
            message="未找到指定的 SOP 重建模板",
        )
    compiled = compile_and_validate_dag(tmpl.dag_definition)

    vols = {
        v.id: v
        for v in db.execute(
            select(Volume).where(Volume.id.in_(unique_vol_ids), Volume.deleted_at.is_(None))
        )
        .scalars()
        .all()
    }
    ordered_vols: list[Volume] = []
    for vid in unique_vol_ids:
        vol = vols.get(vid)
        if vol is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="VOLUME_NOT_FOUND",
                message=f"未找到指定的病例体数据：{vid}",
            )
        ensure_project_access(
            db,
            current_user,
            vol.project_id,
            ip_address=ip_address,
            resource_type="volume",
            resource_id=vol.id,
        )
        if vol.status == "PENDING_DEID_REVIEW":
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="DEID_REVIEW_REQUIRED",
                message=f"病例 {vol.code} 尚未通过门禁一脱敏复核放行，无法加入批量任务",
                detail={"volume_id": str(vol.id), "volume_status": vol.status},
            )
        if vol.status != "READY":
            raise AppError(
                status_code=status.HTTP_409_CONFLICT,
                code="VOLUME_NOT_READY",
                message=f"病例 {vol.code} 状态为 {vol.status}，仅 READY 状态病例允许批量重建",
                detail={"volume_id": str(vol.id), "volume_status": vol.status},
            )
        ordered_vols.append(vol)

    if payload.project_id is not None:
        proj = ensure_project_access(
            db,
            current_user,
            payload.project_id,
            ip_address=ip_address,
            resource_type="batch",
            resource_id=payload.project_id,
        )
        target_project_id = proj.id if proj is not None else get_or_create_default_project(db).id
    else:
        first_pid = ordered_vols[0].project_id if ordered_vols else None
        target_project_id = first_pid or get_or_create_default_project(db).id

    batch = Batch(
        id=uuid.uuid4(),
        project_id=target_project_id,
        template_id=tmpl.id,
        name=payload.name.strip(),
        total_count=len(ordered_vols),
        created_by=current_user.id,
    )
    db.add(batch)
    db.flush()

    created_run_ids: list[uuid.UUID] = []
    for vol in ordered_vols:
        run = PipelineRun(
            id=uuid.uuid4(),
            template_id=tmpl.id,
            volume_id=vol.id,
            batch_id=batch.id,
            parent_run_id=None,
            status="QUEUED",
            review_status="NONE",
            dag_snapshot=compiled.snapshot,
            progress=0.0,
            triggered_by=current_user.id,
        )
        db.add(run)
        db.flush()
        for node_id in compiled.topo_order:
            cnode = compiled.nodes[node_id]
            db.add(
                NodeExecution(
                    id=uuid.uuid4(),
                    run_id=run.id,
                    node_id=node_id,
                    operator_id=cnode.operator.operator_id,
                    operator_version=cnode.operator.version,
                    queue_name="q_compute",
                    status="PENDING",
                    params=cnode.params,
                    input_artifact_ids={},
                    cache_hit=False,
                    progress=0.0,
                )
            )
        created_run_ids.append(run.id)

    record_audit_log(
        db,
        action="BATCH_CREATED",
        resource_type="batch",
        user_id=current_user.id,
        resource_id=str(batch.id),
        detail={
            "name": batch.name,
            "template_id": str(tmpl.id),
            "volume_count": len(ordered_vols),
            "run_ids": [str(rid) for rid in created_run_ids],
        },
        ip_address=ip_address,
    )
    db.commit()

    # Dispatch advance_run after DB commit for each created run.
    from app.workers.tasks_orchestrate import advance_run

    for rid in created_run_ids:
        try:
            advance_run.apply_async(args=[str(rid)], queue="q_default")
        except Exception as exc:
            logger.error("Failed to dispatch batch run %s: %s", rid, type(exc).__name__)

    return get_batch_detail(db, batch_id=batch.id, current_user=current_user, ip_address=ip_address)


def get_batch_detail(
    db: Session,
    *,
    batch_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> BatchDetailRead:
    batch = db.get(Batch, batch_id)
    if batch is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="BATCH_NOT_FOUND",
            message="未找到指定的批量作业批次",
        )
    ensure_project_access(
        db,
        current_user,
        batch.project_id,
        ip_address=ip_address,
        resource_type="batch",
        resource_id=batch.id,
    )

    summary = _assemble_batch_summaries(db, [batch])[0]
    runs = list(
        db.execute(
            select(PipelineRun)
            .where(PipelineRun.batch_id == batch.id, PipelineRun.deleted_at.is_(None))
            .order_by(PipelineRun.created_at.desc())
        )
        .scalars()
        .all()
    )
    vol_ids = {r.volume_id for r in runs}
    vol_map = (
        dict(db.execute(select(Volume.id, Volume.code).where(Volume.id.in_(vol_ids))).all())
        if vol_ids
        else {}
    )
    run_ids = [r.id for r in runs]
    node_stats: dict[uuid.UUID, tuple[int, int]] = {}
    if run_ids:
        rows = db.execute(
            select(
                NodeExecution.run_id,
                func.count(NodeExecution.id),
                func.count(NodeExecution.id).filter(NodeExecution.cache_hit.is_(True)),
            )
            .where(NodeExecution.run_id.in_(run_ids))
            .group_by(NodeExecution.run_id)
        ).all()
        for rid, total_n, hit_n in rows:
            node_stats[rid] = (int(total_n or 0), int(hit_n or 0))

    run_items = [
        BatchRunItemRead(
            id=r.id,
            volume_id=r.volume_id,
            volume_code=vol_map.get(r.volume_id),
            status=r.status,
            review_status=r.review_status,
            progress=r.progress,
            cache_hit_nodes=node_stats.get(r.id, (0, 0))[1],
            total_nodes=node_stats.get(r.id, (0, 0))[0],
            created_at=r.created_at,
            finished_at=r.finished_at,
        )
        for r in runs
    ]
    return BatchDetailRead(**summary.model_dump(), runs=run_items)


def rerun_failed_in_batch(
    db: Session,
    *,
    batch_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> BatchRerunFailedResponse:
    batch = db.execute(select(Batch).where(Batch.id == batch_id).with_for_update()).scalar_one_or_none()
    if batch is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="BATCH_NOT_FOUND",
            message="未找到指定的批量作业批次",
        )
    ensure_project_access(
        db,
        current_user,
        batch.project_id,
        ip_address=ip_address,
        resource_type="batch",
        resource_id=batch.id,
    )

    all_runs = list(
        db.execute(
            select(PipelineRun)
            .where(PipelineRun.batch_id == batch.id, PipelineRun.deleted_at.is_(None))
            .order_by(PipelineRun.created_at.desc())
        )
        .scalars()
        .all()
    )
    # Pick the latest run per volume; only rerun volumes whose latest attempt is FAILED.
    latest_by_vol: dict[uuid.UUID, PipelineRun] = {}
    for r in all_runs:
        if r.volume_id not in latest_by_vol:
            latest_by_vol[r.volume_id] = r

    failed_targets = [r for r in latest_by_vol.values() if r.status == "FAILED"]
    if not failed_targets:
        return BatchRerunFailedResponse(batch_id=batch.id, rerun_count=0, new_run_ids=[])

    new_run_ids: list[uuid.UUID] = []
    for prev in failed_targets:
        vol = db.execute(
            select(Volume).where(Volume.id == prev.volume_id, Volume.deleted_at.is_(None))
        ).scalar_one_or_none()
        if vol is None or vol.status != "READY":
            continue
        compiled = compile_and_validate_dag(prev.dag_snapshot)
        new_run = PipelineRun(
            id=uuid.uuid4(),
            template_id=prev.template_id,
            volume_id=prev.volume_id,
            batch_id=batch.id,
            parent_run_id=prev.id,
            status="QUEUED",
            review_status="NONE",
            dag_snapshot=compiled.snapshot,
            progress=0.0,
            triggered_by=current_user.id,
        )
        db.add(new_run)
        db.flush()
        for node_id in compiled.topo_order:
            cnode = compiled.nodes[node_id]
            db.add(
                NodeExecution(
                    id=uuid.uuid4(),
                    run_id=new_run.id,
                    node_id=node_id,
                    operator_id=cnode.operator.operator_id,
                    operator_version=cnode.operator.version,
                    queue_name="q_compute",
                    status="PENDING",
                    params=cnode.params,
                    input_artifact_ids={},
                    cache_hit=False,
                    progress=0.0,
                )
            )
        new_run_ids.append(new_run.id)

    batch.total_count = len(all_runs) + len(new_run_ids)
    record_audit_log(
        db,
        action="BATCH_RERUN_FAILED",
        resource_type="batch",
        user_id=current_user.id,
        resource_id=str(batch.id),
        detail={"rerun_count": len(new_run_ids), "new_run_ids": [str(rid) for rid in new_run_ids]},
        ip_address=ip_address,
    )
    db.commit()

    from app.workers.tasks_orchestrate import advance_run

    for rid in new_run_ids:
        try:
            advance_run.apply_async(args=[str(rid)], queue="q_default")
        except Exception as exc:
            logger.error("Failed to dispatch batch rerun %s: %s", rid, type(exc).__name__)

    return BatchRerunFailedResponse(
        batch_id=batch.id,
        rerun_count=len(new_run_ids),
        new_run_ids=new_run_ids,
    )
