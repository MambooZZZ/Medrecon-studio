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
from app.schemas.pipeline import (
    LineageEdgeRead,
    LineageNodeRead,
    NodeExecutionRead,
    RunCreate,
    RunDetailRead,
    RunLineageRead,
    RunRead,
)
from app.schemas.volume import ArtifactRead
from app.services.audit_service import record_audit_log
from app.services.dag_compiler import compile_and_validate_dag
from app.services.orchestrator import (
    NON_TERMINAL_RUN_STATES,
    TERMINAL_RUN_STATES,
    trigger_reconcile_throttled,
)
from app.services.project_service import ensure_project_access, visible_project_condition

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
    ensure_project_access(
        db,
        current_user,
        volume.project_id,
        ip_address=ip_address,
        resource_type="volume",
        resource_id=volume.id,
    )
    # Gate 1 enforcement: block DICOM volumes pending de-identification review with explicit 409 code.
    if volume.status == "PENDING_DEID_REVIEW":
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="DEID_REVIEW_REQUIRED",
            message="该 DICOM 病例尚未通过门禁一脱敏复核放行，请先核验脱敏报告并确认放行",
            detail={"volume_status": volume.status},
        )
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
    current_user: User | None = None,
    project_id: uuid.UUID | None = None,
    run_status: str | None = None,
    batch_id: uuid.UUID | None = None,
    review_status: str | None = None,
    ip_address: str | None = None,
) -> tuple[list[RunRead], int]:
    vol_filters = [Volume.deleted_at.is_(None)]
    if project_id is not None:
        if current_user is not None:
            ensure_project_access(
                db,
                current_user,
                project_id,
                ip_address=ip_address,
                resource_type="run_list",
                resource_id=project_id,
            )
        vol_filters.append(Volume.project_id == project_id)
    elif current_user is not None:
        vis = visible_project_condition(current_user, Volume.project_id)
        if vis is not None:
            vol_filters.append(vis)

    visible_vol_ids = select(Volume.id).where(*vol_filters)
    filters = [PipelineRun.deleted_at.is_(None), PipelineRun.volume_id.in_(visible_vol_ids)]
    if volume_id is not None:
        filters.append(PipelineRun.volume_id == volume_id)
    if run_status:
        filters.append(PipelineRun.status == run_status)
    if batch_id is not None:
        filters.append(PipelineRun.batch_id == batch_id)
    if review_status:
        filters.append(PipelineRun.review_status == review_status)

    total = db.execute(select(func.count(PipelineRun.id)).where(*filters)).scalar_one()
    rows = (
        db.execute(
            select(PipelineRun)
            .where(*filters)
            .order_by(PipelineRun.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return [RunRead.model_validate(r) for r in rows], int(total)


def get_run_detail(
    db: Session,
    run_id: uuid.UUID,
    *,
    reconcile: bool = True,
    current_user: User | None = None,
    ip_address: str | None = None,
) -> RunDetailRead:
    run = db.execute(
        select(PipelineRun).where(PipelineRun.id == run_id, PipelineRun.deleted_at.is_(None))
    ).scalar_one_or_none()
    if run is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的重建运行记录",
        )
    if current_user is not None:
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


def cancel_run(
    db: Session,
    *,
    run_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> RunRead:
    """PG single-source cooperative cancellation (strict lock order: pipeline_runs -> node_executions)."""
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

    if run.status in ("CANCELLED", "CANCELLING"):
        return RunRead.model_validate(run)
    if run.status in TERMINAL_RUN_STATES:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="RUN_ALREADY_TERMINAL",
            message=f"当前运行已处于终态（{run.status}），无法取消",
            detail={"status": run.status},
        )

    nodes = list(
        db.execute(
            select(NodeExecution)
            .where(NodeExecution.run_id == run.id)
            .with_for_update()
        )
        .scalars()
        .all()
    )
    has_active_running = any(n.status == "RUNNING" for n in nodes)
    now = datetime.now(UTC)

    if not has_active_running:
        compiled = compile_and_validate_dag(run.dag_snapshot)
        node_by_id = {n.node_id: n for n in nodes}
        for node in nodes:
            if node.status == "QUEUED":
                node.status = "CANCELLED"
                node.finished_at = now
        skip_triggers = ("FAILED", "CANCELLED", "SKIPPED")
        changed = True
        while changed:
            changed = False
            for node_id in compiled.topo_order:
                node = node_by_id.get(node_id)
                if node is None or node.status != "PENDING":
                    continue
                if any(
                    node_by_id[up_id].status in skip_triggers
                    for up_id in compiled.upstream_map[node_id]
                    if up_id in node_by_id
                ):
                    node.status = "SKIPPED"
                    node.finished_at = now
                    changed = True
        for node in nodes:
            if node.status == "PENDING":
                node.status = "CANCELLED"
                node.finished_at = now
        run.status = "CANCELLED"
        run.progress = 1.0
        if run.started_at is None:
            run.started_at = now
        run.finished_at = now
        dispatch_advance = False
    else:
        run.status = "CANCELLING"
        dispatch_advance = True

    record_audit_log(
        db,
        action="RUN_CANCELLED",
        resource_type="pipeline_run",
        user_id=current_user.id,
        resource_id=str(run.id),
        detail={"resulting_status": run.status, "had_running_nodes": has_active_running},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(run)

    if dispatch_advance:
        from app.workers.tasks_orchestrate import advance_run

        try:
            advance_run.apply_async(args=[str(run.id)], queue="q_default")
        except Exception as exc:
            logger.error("Failed to dispatch cancel advance_run for %s: %s", run.id, type(exc).__name__)

    return RunRead.model_validate(run)


def rerun_run(
    db: Session,
    *,
    run_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> RunRead:
    """Create a new immutable Run from an existing Run's dag_snapshot (parent_run_id set)."""
    orig = db.execute(
        select(PipelineRun).where(PipelineRun.id == run_id, PipelineRun.deleted_at.is_(None))
    ).scalar_one_or_none()
    if orig is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的原运行记录",
        )

    volume = db.execute(
        select(Volume).where(Volume.id == orig.volume_id, Volume.deleted_at.is_(None))
    ).scalar_one_or_none()
    if volume is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到关联的病例体数据",
        )
    ensure_project_access(
        db,
        current_user,
        volume.project_id,
        ip_address=ip_address,
        resource_type="volume",
        resource_id=volume.id,
    )
    if volume.status != "READY":
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="VOLUME_NOT_READY",
            message=f"当前病例状态为 {volume.status}，必须处于 READY 状态才允许重跑",
            detail={"volume_status": volume.status},
        )

    compiled = compile_and_validate_dag(orig.dag_snapshot)
    new_run = PipelineRun(
        id=uuid.uuid4(),
        template_id=orig.template_id,
        volume_id=volume.id,
        parent_run_id=orig.id,
        status="QUEUED",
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

    record_audit_log(
        db,
        action="RUN_RERUN_TRIGGERED",
        resource_type="pipeline_run",
        user_id=current_user.id,
        resource_id=str(new_run.id),
        detail={"parent_run_id": str(orig.id), "volume_id": str(volume.id)},
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(new_run)

    from app.workers.tasks_orchestrate import advance_run

    try:
        advance_run.apply_async(args=[str(new_run.id)], queue="q_default")
    except Exception as exc:
        logger.error("Failed to dispatch rerun advance_run for %s: %s", new_run.id, type(exc).__name__)

    return RunRead.model_validate(new_run)


def get_run_lineage(
    db: Session,
    run_id: uuid.UUID,
    *,
    current_user: User | None = None,
    ip_address: str | None = None,
) -> RunLineageRead:
    """Assemble directed lineage graph for a Run including raw source and cross-run cache origins."""
    run = db.execute(
        select(PipelineRun).where(PipelineRun.id == run_id, PipelineRun.deleted_at.is_(None))
    ).scalar_one_or_none()
    if run is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的重建运行记录",
        )
    if current_user is not None:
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

    raw_art = db.execute(
        select(Artifact).where(
            Artifact.volume_id == run.volume_id,
            Artifact.run_id.is_(None),
            Artifact.output_port == "raw",
        )
    ).scalar_one_or_none()

    nodes = list(
        db.execute(select(NodeExecution).where(NodeExecution.run_id == run.id)).scalars().all()
    )
    artifacts = list(
        db.execute(
            select(Artifact).where(Artifact.run_id == run.id).order_by(Artifact.created_at.asc())
        )
        .scalars()
        .all()
    )

    # Resolve cross-run cache root sources
    cache_src_ids = {n.cache_source_node_id for n in nodes if n.cache_source_node_id is not None}
    cache_src_map: dict[uuid.UUID, NodeExecution] = {}
    if cache_src_ids:
        src_rows = (
            db.execute(select(NodeExecution).where(NodeExecution.id.in_(cache_src_ids)))
            .scalars()
            .all()
        )
        cache_src_map = {r.id: r for r in src_rows}

    lineage_nodes: list[LineageNodeRead] = []
    lineage_edges: list[LineageEdgeRead] = []

    raw_graph_id = f"raw:{raw_art.id}" if raw_art is not None else "raw:missing"
    volume = db.get(Volume, run.volume_id)
    lineage_nodes.append(
        LineageNodeRead(
            id=raw_graph_id,
            kind="volume_raw",
            label=f"原始 CT ({volume.code if volume else str(run.volume_id)[:8]})",
            status=volume.status if volume else None,
            artifact_id=raw_art.id if raw_art else None,
            artifact_type=raw_art.artifact_type if raw_art else "CT_VOLUME_HU",
            output_port="raw",
            size_bytes=raw_art.size_bytes if raw_art else None,
        )
    )

    # Preserve DAG snapshot topological ordering where possible
    snapshot_order = [
        n["id"]
        for n in (run.dag_snapshot or {}).get("nodes", [])
        if isinstance(n, dict) and n.get("type") == "operator" and n.get("id")
    ]
    order_idx = {nid: idx for idx, nid in enumerate(snapshot_order)}
    nodes_sorted = sorted(nodes, key=lambda n: (order_idx.get(n.node_id, 9999), n.node_id))

    art_by_id: dict[uuid.UUID, Artifact] = {a.id: a for a in artifacts}
    node_graph_id_by_key: dict[str, str] = {}
    source_node_def = next(
        (
            n.get("id")
            for n in (run.dag_snapshot or {}).get("nodes", [])
            if isinstance(n, dict) and n.get("type") == "volume_source"
        ),
        "input_raw",
    )

    for n in nodes_sorted:
        nid = f"node:{n.node_id}"
        node_graph_id_by_key[n.node_id] = nid
        src_exec = cache_src_map.get(n.cache_source_node_id) if n.cache_source_node_id else None
        dur = (n.metrics or {}).get("duration_ms")
        lineage_nodes.append(
            LineageNodeRead(
                id=nid,
                kind="operator_node",
                label=n.node_id,
                status=n.status,
                operator_id=n.operator_id,
                cache_hit=n.cache_hit,
                cache_source_node_id=n.cache_source_node_id,
                cache_source_run_id=src_exec.run_id if src_exec else None,
                cache_source_node_key=src_exec.node_id if src_exec else None,
                duration_ms=float(dur) if isinstance(dur, (int, float)) else None,
            )
        )

    # Edges from frozen DAG snapshot
    for edge in (run.dag_snapshot or {}).get("edges", []):
        if not isinstance(edge, dict):
            continue
        src_key = str(edge.get("source_node", ""))
        tgt_key = str(edge.get("target_node", ""))
        src_port = str(edge.get("source_port", ""))
        tgt_port = str(edge.get("target_port", ""))
        target_gid = node_graph_id_by_key.get(tgt_key)
        if not target_gid:
            continue
        source_gid = raw_graph_id if src_key == source_node_def else node_graph_id_by_key.get(src_key)
        if not source_gid:
            continue
        lineage_edges.append(
            LineageEdgeRead(
                source=source_gid,
                target=target_gid,
                label=f"{src_port} → {tgt_port}" if src_port or tgt_port else None,
                edge_kind="data",
            )
        )

    # Node output artifacts and run-level artifacts (screenshots / reports)
    for art in artifacts:
        if art.source_node_execution_id is not None:
            owner_exec = next((n for n in nodes_sorted if n.id == art.source_node_execution_id), None)
            if owner_exec is None:
                continue
            art_gid = f"art:{art.id}"
            lineage_nodes.append(
                LineageNodeRead(
                    id=art_gid,
                    kind="artifact",
                    label=f"{owner_exec.node_id}.{art.output_port}",
                    artifact_id=art.id,
                    artifact_type=art.artifact_type,
                    output_port=art.output_port,
                    cache_hit=owner_exec.cache_hit,
                    size_bytes=art.size_bytes,
                )
            )
            lineage_edges.append(
                LineageEdgeRead(
                    source=f"node:{owner_exec.node_id}",
                    target=art_gid,
                    label=art.artifact_type,
                    edge_kind="cache_reuse" if owner_exec.cache_hit else "data",
                )
            )
        else:
            rart_gid = f"run_art:{art.id}"
            lineage_nodes.append(
                LineageNodeRead(
                    id=rart_gid,
                    kind="run_artifact",
                    label=f"{art.output_port} ({art.artifact_type})",
                    artifact_id=art.id,
                    artifact_type=art.artifact_type,
                    output_port=art.output_port,
                    size_bytes=art.size_bytes,
                )
            )
            lineage_edges.append(
                LineageEdgeRead(
                    source=node_graph_id_by_key.get(nodes_sorted[-1].node_id, raw_graph_id)
                    if nodes_sorted
                    else raw_graph_id,
                    target=rart_gid,
                    label=art.artifact_type,
                    edge_kind="run_output",
                )
            )

    _ = art_by_id  # keep clarity
    return RunLineageRead(
        run_id=run.id,
        volume_id=run.volume_id,
        parent_run_id=run.parent_run_id,
        nodes=lineage_nodes,
        edges=lineage_edges,
    )
