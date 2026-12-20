"""Compute-plane operator execution task running on q_compute with double-lock commit."""

from __future__ import annotations

import logging
import shutil
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from medrecon_engine.core.exceptions import EngineError, OperationCancelled
from medrecon_engine.core.io import compute_sha256
from medrecon_engine.core.metrics import compute_artifact_metrics
from medrecon_engine.core.preview import generate_preview_nifti
from medrecon_engine.core.registry import get_default_registry
from medrecon_engine.core.types import ArtifactType
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_session_factory
from app.core.logging import get_logger
from app.core.storage import StorageBackend, get_storage
from app.models.artifact import Artifact
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.volume import Volume
from app.workers.celery_app import celery_app

logger = get_logger(__name__)

THROTTLE_INTERVAL_S = 2.0
CANCEL_RUN_STATES = ("CANCELLING", "CANCELLED")


class WorkerExecutionContext:
    """Injects throttled PG progress reporting and PG-only cancel checks into operators."""

    def __init__(
        self,
        *,
        work_dir: Path,
        session_factory: sessionmaker[Session],
        run_id: uuid.UUID,
        node_exec_id: uuid.UUID,
        node_logger: logging.Logger,
        throttle_s: float = THROTTLE_INTERVAL_S,
    ) -> None:
        self.work_dir = work_dir
        self._session_factory = session_factory
        self._run_id = run_id
        self._node_exec_id = node_exec_id
        self.logger = node_logger
        self._throttle_s = throttle_s
        self._last_progress_ts = 0.0
        self._last_cancel_ts = 0.0

    def report_progress(self, fraction: float, message: str = "") -> None:
        now = time.monotonic()
        if fraction < 1.0 and (now - self._last_progress_ts) < self._throttle_s:
            return
        self._last_progress_ts = now
        clamped = max(0.0, min(1.0, float(fraction)))
        try:
            with self._session_factory() as db:
                node = db.get(NodeExecution, self._node_exec_id)
                if node is not None and node.status == "RUNNING":
                    node.progress = round(clamped, 4)
                    db.commit()
        except Exception as exc:
            self.logger.warning("Progress update skipped: %s", type(exc).__name__)
        if message:
            self.logger.info("[%3.0f%%] %s", clamped * 100.0, message)

    def check_cancelled(self) -> None:
        now = time.monotonic()
        if (now - self._last_cancel_ts) < self._throttle_s:
            return
        self._last_cancel_ts = now
        with self._session_factory() as db:
            run_status = db.execute(
                select(PipelineRun.status).where(PipelineRun.id == self._run_id)
            ).scalar_one_or_none()
        if run_status in CANCEL_RUN_STATES:
            raise OperationCancelled("任务已被用户取消")


def _extract_volume_preview_grid(volume: Volume) -> tuple[tuple[int, int, int], np.ndarray] | None:
    meta = volume.spatial_meta or {}
    shape = meta.get("shape")
    affine = meta.get("affine_4x4")
    if not (isinstance(shape, list) and len(shape) == 3 and isinstance(affine, list)):
        return None
    from medrecon_engine.core.preview import compute_preview_grid

    return compute_preview_grid(
        (int(shape[0]), int(shape[1]), int(shape[2])),
        np.asarray(affine, dtype=np.float64),
        max_dim=256,
    )


def _artifact_extension(artifact_type: ArtifactType) -> str:
    if artifact_type in (ArtifactType.CT_VOLUME_HU, ArtifactType.MASK_LABEL):
        return ".nii.gz"
    if artifact_type == ArtifactType.MESH_STL:
        return ".stl"
    if artifact_type == ArtifactType.METRICS_JSON:
        return ".json"
    return ".bin"


def _enqueue_advance_run(run_id: uuid.UUID) -> None:
    from app.workers.tasks_orchestrate import advance_run

    advance_run.apply_async(args=[str(run_id)], queue="q_default")


def run_execute_node(
    node_exec_id_str: str,
    *,
    session_factory: sessionmaker[Session] | None = None,
    storage: StorageBackend | None = None,
    after_finish_hook: Any = None,
    enqueue_advance: bool = True,
) -> str:
    """Execute one node with claim lock, isolated temp dir, and double-lock commit.

    `after_finish_hook` is an optional test hook invoked right after operator computation
    and BEFORE the second FOR UPDATE commit lock to simulate late/zombie worker races.
    """
    node_exec_id = uuid.UUID(node_exec_id_str)
    sf = session_factory or get_session_factory()
    st = storage or get_storage()
    registry = get_default_registry()

    run_id: uuid.UUID | None = None
    volume_id: uuid.UUID | None = None
    node_id_label = ""
    operator_id = ""
    params: dict[str, Any] = {}
    input_artifact_ids: dict[str, str] = {}
    input_paths: dict[str, Path] = {}
    preview_grid: tuple[tuple[int, int, int], np.ndarray] | None = None
    work_dir: Path | None = None

    # 1) Idempotent claim lock: ALWAYS lock pipeline_runs -> node_executions to prevent deadlocks.
    with sf() as db:
        parent_run_id = db.execute(
            select(NodeExecution.run_id).where(NodeExecution.id == node_exec_id)
        ).scalar_one_or_none()
        if parent_run_id is None:
            logger.warning("execute_node: node_exec %s not found", node_exec_id)
            return "MISSING"
        run = db.execute(
            select(PipelineRun).where(PipelineRun.id == parent_run_id).with_for_update()
        ).scalar_one()
        node = db.execute(
            select(NodeExecution).where(NodeExecution.id == node_exec_id).with_for_update()
        ).scalar_one_or_none()
        if node is None:
            logger.warning("execute_node: node_exec %s not found", node_exec_id)
            return "MISSING"
        run_id = run.id
        volume_id = run.volume_id

        if run.deleted_at is not None:
            return "DELETED"
        if run.status in CANCEL_RUN_STATES:
            if node.status in ("PENDING", "QUEUED"):
                node.status = "CANCELLED"
                node.finished_at = datetime.now(UTC)
                db.commit()
            if enqueue_advance:
                _enqueue_advance_run(run.id)
            return "CANCELLED"
        if node.status != "QUEUED":
            logger.info("execute_node: skip node %s in status %s", node_exec_id, node.status)
            return node.status

        now = datetime.now(UTC)
        node.status = "RUNNING"
        node.started_at = now
        if run.started_at is None:
            run.started_at = now
        if run.status == "QUEUED":
            run.status = "RUNNING"

        node_id_label = node.node_id
        operator_id = node.operator_id
        params = dict(node.params or {})
        input_artifact_ids = dict(node.input_artifact_ids or {})

        for port, art_id_str in input_artifact_ids.items():
            art = db.get(Artifact, uuid.UUID(str(art_id_str)))
            if art is None:
                node.status = "FAILED"
                node.error_message = f"缺少输入产物 ({port})"
                node.finished_at = datetime.now(UTC)
                db.commit()
                if enqueue_advance:
                    _enqueue_advance_run(run.id)
                return "FAILED"
            input_paths[port] = st.resolve_path(art.storage_key)

        volume = db.get(Volume, run.volume_id)
        if volume is not None:
            preview_grid = _extract_volume_preview_grid(volume)
        db.commit()

    # 2) Isolated computation inside private work_dir.
    outcome = "FAILED"
    try:
        operator = registry.get(operator_id)
        work_dir = st.make_temp_work_dir(prefix=f"node_{node_exec_id.hex[:8]}_")
        ctx = WorkerExecutionContext(
            work_dir=work_dir,
            session_factory=sf,
            run_id=run_id,
            node_exec_id=node_exec_id,
            node_logger=logger,
        )
        t0 = time.perf_counter()
        validated_params = operator.params_schema.model_validate(params)
        output_paths = operator.run(input_paths, validated_params, ctx)
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        # Prepare previews and metadata in work_dir BEFORE acquiring the commit lock.
        staged_outputs: list[dict[str, Any]] = []
        node_metrics: dict[str, Any] = {"duration_ms": duration_ms}
        for port, art_type in operator.output_spec.items():
            out_file = Path(output_paths[port])
            ext = _artifact_extension(art_type)
            dest_key = f"runs/{run_id}/{node_id_label}/{port}{ext}"
            preview_local: Path | None = None
            preview_dest_key: str | None = None

            if art_type in (ArtifactType.CT_VOLUME_HU, ArtifactType.MASK_LABEL):
                preview_local = work_dir / f"{port}.preview.nii.gz"
                generate_preview_nifti(
                    out_file,
                    preview_local,
                    target_grid=preview_grid,
                    is_mask=(art_type == ArtifactType.MASK_LABEL),
                    max_dim=256,
                )
                preview_dest_key = f"runs/{run_id}/{node_id_label}/{port}.preview.nii.gz"

            art_meta = compute_artifact_metrics(art_type, out_file)
            if art_type == ArtifactType.METRICS_JSON:
                node_metrics.update(art_meta)
            elif art_type == ArtifactType.MASK_LABEL:
                node_metrics["mask_volume_cm3"] = art_meta.get("mask_volume_cm3")
                node_metrics["foreground_voxels"] = art_meta.get("foreground_voxels")
            elif art_type == ArtifactType.MESH_STL:
                node_metrics["face_count"] = art_meta.get("face_count")
                node_metrics["is_watertight"] = art_meta.get("is_watertight")
                node_metrics["volume_cm3"] = art_meta.get("volume_cm3")

            staged_outputs.append(
                {
                    "port": port,
                    "artifact_type": art_type.value,
                    "local_path": out_file,
                    "dest_key": dest_key,
                    "preview_local": preview_local,
                    "preview_dest_key": preview_dest_key,
                    "sha256": compute_sha256(out_file),
                    "size_bytes": out_file.stat().st_size,
                    "metadata": art_meta,
                }
            )

        if after_finish_hook is not None:
            after_finish_hook()

        # 3) Double-lock commit check: ALWAYS lock pipeline_runs -> node_executions.
        with sf() as db:
            locked_run = db.execute(
                select(PipelineRun).where(PipelineRun.id == run_id).with_for_update()
            ).scalar_one()
            locked_node = db.execute(
                select(NodeExecution).where(NodeExecution.id == node_exec_id).with_for_update()
            ).scalar_one()

            if locked_node.status != "RUNNING" or locked_run.deleted_at is not None:
                logger.warning(
                    "Zombie commit discarded for node %s (current status=%s)",
                    node_exec_id,
                    locked_node.status,
                )
                outcome = "DISCARDED"
            elif locked_run.status in CANCEL_RUN_STATES:
                locked_node.status = "CANCELLED"
                locked_node.finished_at = datetime.now(UTC)
                db.commit()
                outcome = "CANCELLED"
            else:
                for item in staged_outputs:
                    stored_key = st.put_file_atomic(item["local_path"], item["dest_key"])
                    stored_preview_key: str | None = None
                    if item["preview_local"] is not None and item["preview_dest_key"] is not None:
                        stored_preview_key = st.put_file_atomic(
                            item["preview_local"], item["preview_dest_key"]
                        )
                    art = Artifact(
                        volume_id=volume_id,
                        run_id=run_id,
                        source_node_execution_id=node_exec_id,
                        output_port=item["port"],
                        artifact_type=item["artifact_type"],
                        storage_key=stored_key,
                        preview_storage_key=stored_preview_key,
                        sha256=item["sha256"],
                        size_bytes=item["size_bytes"],
                        artifact_metadata=item["metadata"],
                    )
                    db.add(art)
                locked_node.status = "SUCCEEDED"
                locked_node.progress = 1.0
                locked_node.metrics = node_metrics
                locked_node.finished_at = datetime.now(UTC)
                db.commit()
                outcome = "SUCCEEDED"
                logger.info("Node %s (%s) succeeded in %.1f ms", node_id_label, operator_id, duration_ms)

    except OperationCancelled:
        _finish_node_if_running(sf, node_exec_id, status="CANCELLED", error_message="任务已取消")
        outcome = "CANCELLED"
    except EngineError as exc:
        logger.warning("Node %s failed with %s: %s", node_exec_id, exc.code, exc.message)
        _finish_node_if_running(sf, node_exec_id, status="FAILED", error_message=f"[{exc.code}] {exc.message}")
        outcome = "FAILED"
    except Exception as exc:
        logger.exception("Unexpected error in node %s: %s", node_exec_id, type(exc).__name__)
        _finish_node_if_running(
            sf,
            node_exec_id,
            status="FAILED",
            error_message="算子执行失败，请检查输入数据与参数配置",
        )
        outcome = "FAILED"
    finally:
        if work_dir is not None and work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
        if enqueue_advance and run_id is not None:
            try:
                _enqueue_advance_run(run_id)
            except Exception as exc:
                logger.error("Failed to enqueue advance_run for %s: %s", run_id, type(exc).__name__)

    return outcome


def _finish_node_if_running(
    session_factory: sessionmaker[Session],
    node_exec_id: uuid.UUID,
    *,
    status: str,
    error_message: str | None,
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
        if node is not None and node.status == "RUNNING":
            node.status = status
            node.error_message = error_message
            node.finished_at = datetime.now(UTC)
            db.commit()


@celery_app.task(name="app.workers.tasks_compute.execute_node")
def execute_node(node_exec_id_str: str) -> str:
    return run_execute_node(node_exec_id_str)
