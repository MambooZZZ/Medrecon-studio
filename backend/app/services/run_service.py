"""PipelineRun creation, listing, detail assembly (with run_artifacts), and soft delete."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import get_logger
from app.models.artifact import Artifact
from app.models.pipeline import NodeExecution, PipelineRun, PipelineTemplate
from app.models.user import User
from app.models.volume import Volume
from app.schemas.pipeline import NodeExecutionRead, RunCreate, RunDetailRead, RunRead
from app.schemas.volume import ArtifactRead
from app.services.audit_service import record_audit_log
from app.services.dag_compiler import compile_and_validate_dag
from app.services.orchestrator import NON_TERMINAL_RUN_STATES, trigger_reconcile_throttled

logger = get_logger(__name__)


def create_run(
    db: Session,
    *,
    payload: RunCreate,
    current_user: User,
    ip_address: str | None = None,
) -> RunRead:
    volume = db.execute(
        select(Volume).where(Volume.id == payload.volume_id, Volume.deleted_at.is_(None))
    ).scalar_one_or_none()
    if volume is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到指定的病例体数据",
        )
    # SRS FR-6.1 / FR-4.3 gate: future PENDING_DEID_REVIEW / REJECTED are automatically blocked.
    if volume.status != "READY":
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="VOLUME_NOT_READY",
            message=f"当前病例状态为 {volume.status}，必须处于 READY 状态才允许发起重建",
            detail={"volume_status": volume.status},
        )

    dag_def = payload.dag_definition
    template_id: uuid.UUID | None = None
    if dag_def is None:
        if payload.template_id is None:
            raise AppError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code="MISSING_DAG_OR_TEMPLATE",
                message="请提供 template_id 或 dag_definition",
            )
        tmpl = db.get(PipelineTemplate, payload.template_id)
        if tmpl is None:
            raise AppError(
                status_code=status.HTTP_404_NOT_FOUND,
                code="TEMPLATE_NOT_FOUND",
                message="未找到指定的流水线模板",
            )
        dag_def = tmpl.dag_definition
        template_id = tmpl.id
    elif payload.template_id is not None:
        tmpl = db.get(PipelineTemplate, payload.template_id)
        if tmpl is not None:
            template_id = tmpl.id

    compiled = compile_and_validate_dag(dag_def)

    run = PipelineRun(
        id=uuid.uuid4(),
        template_id=template_id,
        volume_id=volume.id,
        parent_run_id=None,
        status="QUEUED",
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

    record_audit_log(
        db,
        action="RUN_TRIGGERED",
        resource_type="pipeline_run",
        user_id=current_user.id,
        resource_id=str(run.id),
        detail={"volume_id": str(volume.id), "template_id": str(template_id) if template_id else None},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(run)

    # Dispatch orchestration after commit.
    from app.workers.tasks_orchestrate import advance_run

    try:
        advance_run.apply_async(args=[str(run.id)], queue="q_default")
    except Exception as exc:
        logger.error("Failed to dispatch initial advance_run for %s: %s", run.id, type(exc).__name__)

    return RunRead.model_validate(run)


def list_runs(
    db: Session,
    *,
    volume_id: uuid.UUID | None,
    page: int,
    size: int,
) -> tuple[list[RunRead], int]:
    stmt = select(PipelineRun).where(PipelineRun.deleted_at.is_(None))
    count_stmt = select(func.count(PipelineRun.id)).where(PipelineRun.deleted_at.is_(None))
    if volume_id is not None:
        stmt = stmt.where(PipelineRun.volume_id == volume_id)
        count_stmt = count_stmt.where(PipelineRun.volume_id == volume_id)

    total = db.execute(count_stmt).scalar_one()
    rows = (
        db.execute(
            stmt.order_by(PipelineRun.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return [RunRead.model_validate(r) for r in rows], int(total)


def get_run_detail(db: Session, run_id: uuid.UUID, *, reconcile: bool = True) -> RunDetailRead:
    run = db.execute(
        select(PipelineRun).where(PipelineRun.id == run_id, PipelineRun.deleted_at.is_(None))
    ).scalar_one_or_none()
    if run is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的重建运行记录",
        )

    if reconcile and run.status in NON_TERMINAL_RUN_STATES:
        trigger_reconcile_throttled(run.id)

    nodes = (
        db.execute(
            select(NodeExecution)
            .where(NodeExecution.run_id == run.id)
            .order_by(NodeExecution.node_id.asc())
        )
        .scalars()
        .all()
    )
    artifacts = (
        db.execute(
            select(Artifact)
            .where(Artifact.run_id == run.id)
            .order_by(Artifact.created_at.asc())
        )
        .scalars()
        .all()
    )
    by_node: dict[uuid.UUID, list[ArtifactRead]] = {}
    run_artifacts: list[ArtifactRead] = []
    for art in artifacts:
        read = ArtifactRead.model_validate(art)
        if art.source_node_execution_id is None:
            run_artifacts.append(read)
        else:
            by_node.setdefault(art.source_node_execution_id, []).append(read)

    # Order nodes according to frozen dag_snapshot if available.
    snapshot_order = [
        n["id"]
        for n in (run.dag_snapshot or {}).get("nodes", [])
        if isinstance(n, dict) and n.get("type") == "operator" and n.get("id")
    ]
    order_idx = {nid: idx for idx, nid in enumerate(snapshot_order)}
    nodes_sorted = sorted(nodes, key=lambda n: (order_idx.get(n.node_id, 9999), n.node_id))

    node_reads = [
        NodeExecutionRead(
            **{
                k: getattr(n, k)
                for k in (
                    "id",
                    "run_id",
                    "node_id",
                    "operator_id",
                    "operator_version",
                    "queue_name",
                    "status",
                    "params",
                    "input_artifact_ids",
                    "cache_key",
                    "cache_hit",
                    "cache_source_node_id",
                    "progress",
                    "metrics",
                    "error_message",
                    "queued_at",
                    "started_at",
                    "finished_at",
                )
            },
            artifacts=by_node.get(n.id, []),
        )
        for n in nodes_sorted
    ]
    base = RunRead.model_validate(run)
    return RunDetailRead(
        **base.model_dump(),
        nodes=node_reads,
        run_artifacts=run_artifacts,
    )


def soft_delete_run(
    db: Session,
    *,
    run_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> None:
    run = db.execute(
        select(PipelineRun)
        .where(PipelineRun.id == run_id, PipelineRun.deleted_at.is_(None))
        .with_for_update()
    ).scalar_one_or_none()
    if run is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的重建运行记录",
        )
    if current_user.role != "ADMIN" and run.triggered_by != current_user.id:
        raise AppError(
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            message="仅管理员或任务提交者可删除该运行记录",
        )
    if run.status in NON_TERMINAL_RUN_STATES:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="RUN_IS_ACTIVE",
            message="运行中的任务禁止删除，请等待结束或先取消",
            detail={"status": run.status},
        )
    run.deleted_at = datetime.now(UTC)
    record_audit_log(
        db,
        action="RUN_DELETED",
        resource_type="pipeline_run",
        user_id=current_user.id,
        resource_id=str(run.id),
        detail={"volume_id": str(run.volume_id)},
        ip_address=ip_address,
    )
    db.commit()
