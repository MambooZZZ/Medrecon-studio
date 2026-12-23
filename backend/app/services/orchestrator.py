"""PostgreSQL row-locked DAG orchestrator, timeout reconciliation, and throttled triggers.

Strictly obeys blueprint v2.5 §4.4 & AGENTS.md §1/§4:
- NO `dispatched_at` column and NO `QUEUED` auto-redispatch.
- Only `RUNNING` timeout reconciliation (`timeout_s + 120s`).
- NO Redis cancel key; PostgreSQL `pipeline_runs.status` is the single source of truth.
- Redis holds ONLY Celery broker messages and `reconcile:throttle:{run_id}` (NX EX 30).
"""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import redis
from medrecon_engine.core.dag import compile_dag
from medrecon_engine.core.registry import get_default_registry
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.logging import get_logger
from app.core.storage import StorageBackend, get_storage
from app.models.artifact import Artifact
from app.models.pipeline import NodeExecution, PipelineRun
from app.services.cache_resolver import clone_logical_artifacts, compute_cache_key, find_valid_cache

logger = get_logger(__name__)

NON_TERMINAL_RUN_STATES = ("QUEUED", "RUNNING", "CANCELLING")
TERMINAL_RUN_STATES = ("SUCCEEDED", "FAILED", "CANCELLED")
TERMINAL_NODE_STATES = ("SUCCEEDED", "FAILED", "CANCELLED", "SKIPPED")
FAILURE_PROPAGATE_STATES = ("FAILED", "CANCELLED", "SKIPPED")
TIMEOUT_GRACE_SECONDS = 120
RECONCILE_THROTTLE_SECONDS = 30


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _reconcile_running_timeouts(nodes: list[NodeExecution], now: datetime) -> bool:
    """Mark RUNNING nodes exceeding operator timeout_s + 120s grace as FAILED."""
    registry = get_default_registry()
    changed = False
    for node in nodes:
        if node.status != "RUNNING" or node.started_at is None:
            continue
        try:
            timeout_s = int(registry.get(node.operator_id).timeout_s)
        except Exception:
            timeout_s = 600
        started = node.started_at
        if started.tzinfo is None:
            started = started.replace(tzinfo=UTC)
        if now - started > timedelta(seconds=timeout_s + TIMEOUT_GRACE_SECONDS):
            node.status = "FAILED"
            node.error_message = "Execution timed out or worker lost"
            node.finished_at = now
            changed = True
            logger.warning("Reconciled timed-out RUNNING node %s (run=%s)", node.id, node.run_id)
    return changed


def _update_run_status_and_progress(
    run: PipelineRun,
    nodes: list[NodeExecution],
    now: datetime,
) -> None:
    if not nodes:
        run.progress = 1.0
        run.status = "SUCCEEDED"
        run.finished_at = now
        return

    terminal_count = sum(1 for n in nodes if n.status in TERMINAL_NODE_STATES)
    run.progress = round(terminal_count / len(nodes), 4)

    if any(n.status == "RUNNING" for n in nodes) and run.started_at is None:
        run.started_at = now
        if run.status == "QUEUED":
            run.status = "RUNNING"
    elif run.status == "QUEUED" and any(n.status in ("QUEUED", "SUCCEEDED", "FAILED") for n in nodes):
        if run.started_at is None:
            run.started_at = now
        run.status = "RUNNING"

    if terminal_count == len(nodes):
        if all(n.status == "SUCCEEDED" for n in nodes):
            run.status = "SUCCEEDED"
        elif run.status == "CANCELLING" or any(n.status == "CANCELLED" for n in nodes):
            run.status = "CANCELLED"
        else:
            run.status = "FAILED"
        run.progress = 1.0
        if run.started_at is None:
            run.started_at = now
        run.finished_at = now


def advance_run_tx(db: Session, storage: StorageBackend, run_id: uuid.UUID) -> list[uuid.UUID]:
    """Run one FOR UPDATE orchestration pass inside caller's active transaction."""
    run = db.execute(
        select(PipelineRun).where(PipelineRun.id == run_id).with_for_update()
    ).scalar_one_or_none()
    if run is None or run.deleted_at is not None or run.status in TERMINAL_RUN_STATES:
        return []

    nodes = list(
        db.execute(
            select(NodeExecution)
            .where(NodeExecution.run_id == run.id)
            .with_for_update()
        )
        .scalars()
        .all()
    )
    node_by_id: dict[str, NodeExecution] = {n.node_id: n for n in nodes}
    compiled = compile_dag(run.dag_snapshot, get_default_registry())
    now = _utcnow()

    _reconcile_running_timeouts(nodes, now)
    to_dispatch: list[uuid.UUID] = []

    if run.status == "CANCELLING":
        # First cancel already-queued nodes.
        for node in nodes:
            if node.status == "QUEUED":
                node.status = "CANCELLED"
                node.finished_at = now
        # Propagate SKIPPED to any PENDING node downstream of an active or terminated-non-succeeded node.
        skip_triggers = ("RUNNING", "FAILED", "CANCELLED", "SKIPPED")
        changed = True
        while changed:
            changed = False
            for node_id in compiled.topo_order:
                node = node_by_id[node_id]
                if node.status != "PENDING":
                    continue
                if any(
                    node_by_id[up_id].status in skip_triggers
                    for up_id in compiled.upstream_map[node_id]
                ):
                    node.status = "SKIPPED"
                    node.finished_at = now
                    changed = True
        # Cancel any remaining independent/root PENDING nodes that have no blocking upstream.
        for node in nodes:
            if node.status == "PENDING":
                node.status = "CANCELLED"
                node.finished_at = now
    else:
        raw_artifact = db.execute(
            select(Artifact).where(
                Artifact.volume_id == run.volume_id,
                Artifact.run_id.is_(None),
                Artifact.output_port == "raw",
            )
        ).scalar_one_or_none()
        if raw_artifact is None:
            for node in nodes:
                if node.status == "PENDING":
                    node.status = "FAILED"
                    node.error_message = "缺少病例原始 raw 产物，无法继续执行"
                    node.finished_at = now
            _update_run_status_and_progress(run, nodes, now)
            return []

        changed = True
        while changed:
            changed = False
            # 1) Propagate SKIPPED from failed/cancelled/skipped upstream nodes.
            for node_id in compiled.topo_order:
                node = node_by_id[node_id]
                if node.status != "PENDING":
                    continue
                if any(
                    node_by_id[up_id].status in FAILURE_PROPAGATE_STATES
                    for up_id in compiled.upstream_map[node_id]
                ):
                    node.status = "SKIPPED"
                    node.finished_at = now
                    changed = True

            # 2) Find ready PENDING nodes whose upstreams are all SUCCEEDED.
            for node_id in compiled.topo_order:
                node = node_by_id[node_id]
                if node.status != "PENDING":
                    continue
                if not all(
                    node_by_id[up_id].status == "SUCCEEDED"
                    for up_id in compiled.upstream_map[node_id]
                ):
                    continue

                input_ids: dict[str, str] = {}
                input_shas: dict[str, str] = {}
                missing_input = False
                for port, edge in compiled.input_edges[node_id].items():
                    if edge.source_node == compiled.source_node_id:
                        input_ids[port] = str(raw_artifact.id)
                        input_shas[port] = raw_artifact.sha256
                    else:
                        src_exec = node_by_id[edge.source_node]
                        src_art = db.execute(
                            select(Artifact).where(
                                Artifact.source_node_execution_id == src_exec.id,
                                Artifact.output_port == edge.source_port,
                            )
                        ).scalar_one_or_none()
                        if src_art is None:
                            missing_input = True
                            break
                        input_ids[port] = str(src_art.id)
                        input_shas[port] = src_art.sha256

                if missing_input:
                    node.status = "FAILED"
                    node.error_message = "上游节点缺少预期输出产物"
                    node.finished_at = now
                    changed = True
                    continue

                node.input_artifact_ids = input_ids
                node.cache_key = compute_cache_key(
                    operator_id=node.operator_id,
                    operator_version=node.operator_version,
                    params=node.params,
                    input_port_sha256=input_shas,
                )

                hit = find_valid_cache(db, storage, node.cache_key)
                if hit is not None:
                    hit_node, hit_artifacts = hit
                    clone_logical_artifacts(
                        db,
                        source_artifacts=hit_artifacts,
                        target_run=run,
                        target_node=node,
                    )
                    node.status = "SUCCEEDED"
                    node.cache_hit = True
                    node.cache_source_node_id = hit_node.cache_source_node_id or hit_node.id
                    node.metrics = {**(hit_node.metrics or {}), "duration_ms": 0}
                    node.progress = 1.0
                    node.started_at = now
                    node.finished_at = now
                    changed = True
                else:
                    node.status = "QUEUED"
                    node.queued_at = now
                    to_dispatch.append(node.id)

    prev_status = run.status
    _update_run_status_and_progress(run, nodes, now)
    if prev_status not in TERMINAL_RUN_STATES and run.status in TERMINAL_RUN_STATES:
        from app.services.notification_service import notify_users

        status_label = {
            "SUCCEEDED": "已完成",
            "FAILED": "执行失败",
            "CANCELLED": "已取消",
        }.get(run.status, run.status)
        cache_hits = sum(1 for n in nodes if n.cache_hit)
        notify_users(
            db,
            user_ids=[run.triggered_by],
            ntype="RUN",
            title=f"三维重建任务{status_label} · {str(run.id)[:8]}",
            content=f"流水线运行 {str(run.id)[:8]} 已收敛为「{status_label}」（节点缓存命中 {cache_hits}/{len(nodes)}）。",
            link_path=f"/runs/{run.id}",
        )
    return to_dispatch


def _mark_node_dispatch_failed(
    session_factory: sessionmaker[Session],
    node_exec_id: uuid.UUID,
    error_text: str,
) -> None:
    with session_factory() as db:
        parent_run_id = db.execute(
            select(NodeExecution.run_id).where(NodeExecution.id == node_exec_id)
        ).scalar_one_or_none()
        if parent_run_id is None:
            return
        db.execute(select(PipelineRun).where(PipelineRun.id == parent_run_id).with_for_update())
        node = db.execute(
            select(NodeExecution).where(NodeExecution.id == node_exec_id).with_for_update()
        ).scalar_one_or_none()
        if node is not None and node.status == "QUEUED":
            node.status = "FAILED"
            node.error_message = f"Broker dispatch error: {error_text}"
            node.finished_at = _utcnow()
            db.commit()


def _default_dispatch_node(node_exec_id: uuid.UUID) -> None:
    from app.workers.tasks_compute import execute_node

    execute_node.apply_async(
        args=[str(node_exec_id)],
        queue="q_compute",
        task_id=f"node-{node_exec_id}",
    )


def advance_run_and_dispatch(
    run_id: uuid.UUID,
    *,
    session_factory: sessionmaker[Session] | None = None,
    storage: StorageBackend | None = None,
    dispatch_fn: Callable[[uuid.UUID], None] | None = None,
) -> list[uuid.UUID]:
    """Commit orchestration state first, then dispatch each QUEUED node independently."""
    sf = session_factory or get_session_factory()
    st = storage or get_storage()
    dispatcher = dispatch_fn or _default_dispatch_node

    with sf() as db:
        to_dispatch = advance_run_tx(db, st, run_id)
        db.commit()

    dispatch_failed = False
    dispatched: list[uuid.UUID] = []
    for node_exec_id in to_dispatch:
        try:
            dispatcher(node_exec_id)
            dispatched.append(node_exec_id)
        except Exception as exc:
            logger.error("Failed to dispatch node %s: %s", node_exec_id, type(exc).__name__)
            _mark_node_dispatch_failed(sf, node_exec_id, str(exc))
            dispatch_failed = True

    if dispatch_failed:
        advance_run_and_dispatch(run_id, session_factory=sf, storage=st, dispatch_fn=dispatcher)
    return dispatched


def trigger_reconcile_throttled(
    run_id: uuid.UUID,
    *,
    redis_client: redis.Redis | None = None,
    enqueue_fn: Callable[[uuid.UUID], None] | None = None,
) -> bool:
    """Acquire 30s Redis throttle lock before enqueuing advance_run reconciliation."""
    key = f"reconcile:throttle:{run_id}"
    owns_client = redis_client is None
    client = redis_client
    try:
        if client is None:
            client = redis.from_url(
                get_settings().redis_url,
                socket_connect_timeout=1,
                socket_timeout=1,
            )
        acquired = bool(client.set(key, "1", nx=True, ex=RECONCILE_THROTTLE_SECONDS))
    except Exception as exc:
        logger.warning("Redis throttle unavailable for run %s: %s", run_id, type(exc).__name__)
        return False
    finally:
        if owns_client and client is not None:
            try:
                client.close()
            except Exception:
                pass

    if not acquired:
        return False

    try:
        if enqueue_fn is not None:
            enqueue_fn(run_id)
        else:
            from app.workers.tasks_orchestrate import advance_run

            advance_run.apply_async(args=[str(run_id)], queue="q_default")
        return True
    except Exception as exc:
        logger.warning("Failed to enqueue reconcile for run %s: %s", run_id, type(exc).__name__)
        return False


def reconcile_active_runs_on_startup() -> int:
    """Best-effort dispatch of advance_run for every non-terminal Run on API startup."""
    sf = get_session_factory()
    with sf() as db:
        run_ids = list(
            db.execute(
                select(PipelineRun.id).where(
                    PipelineRun.deleted_at.is_(None),
                    PipelineRun.status.in_(NON_TERMINAL_RUN_STATES),
                )
            )
            .scalars()
            .all()
        )
    if not run_ids:
        return 0

    from app.workers.tasks_orchestrate import advance_run

    enqueued = 0
    for rid in run_ids:
        try:
            advance_run.apply_async(args=[str(rid)], queue="q_default")
            enqueued += 1
        except Exception as exc:
            logger.warning("Startup reconcile failed for run %s: %s", rid, type(exc).__name__)
    return enqueued
