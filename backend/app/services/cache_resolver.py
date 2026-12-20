"""Content-addressed node cache key computation, validation, and logical artifact cloning."""

from __future__ import annotations

import hashlib
from typing import Any

from medrecon_engine.core.dag import canonical_json
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.storage import StorageBackend
from app.models.artifact import Artifact
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.volume import Volume


def compute_cache_key(
    *,
    operator_id: str,
    operator_version: str,
    params: dict[str, Any],
    input_port_sha256: dict[str, str],
) -> str:
    """Compute SHA-256 content cache key per blueprint v2.5 §4.4."""
    sorted_inputs = "|".join(f"{port}:{sha}" for port, sha in sorted(input_port_sha256.items()))
    payload = f"{operator_id}||{operator_version}||{canonical_json(params)}||{sorted_inputs}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def find_valid_cache(
    db: Session,
    storage: StorageBackend,
    cache_key: str,
) -> tuple[NodeExecution, list[Artifact]] | None:
    """Find a SUCCEEDED cached node whose Run/Volume are active and physical files exist."""
    candidates = (
        db.execute(
            select(NodeExecution)
            .join(PipelineRun, PipelineRun.id == NodeExecution.run_id)
            .join(Volume, Volume.id == PipelineRun.volume_id)
            .where(
                NodeExecution.cache_key == cache_key,
                NodeExecution.status == "SUCCEEDED",
                PipelineRun.deleted_at.is_(None),
                Volume.deleted_at.is_(None),
            )
            .order_by(NodeExecution.finished_at.desc())
            .limit(5)
        )
        .scalars()
        .all()
    )
    for node in candidates:
        artifacts = (
            db.execute(
                select(Artifact)
                .where(Artifact.source_node_execution_id == node.id)
                .order_by(Artifact.output_port.asc())
            )
            .scalars()
            .all()
        )
        if not artifacts:
            continue
        all_exist = True
        for art in artifacts:
            if not storage.exists(art.storage_key):
                all_exist = False
                break
            if art.preview_storage_key and not storage.exists(art.preview_storage_key):
                all_exist = False
                break
        if all_exist:
            return node, list(artifacts)
    return None


def clone_logical_artifacts(
    db: Session,
    *,
    source_artifacts: list[Artifact],
    target_run: PipelineRun,
    target_node: NodeExecution,
) -> list[Artifact]:
    """Create logical artifact rows pointing at the same read-only physical storage keys."""
    cloned: list[Artifact] = []
    for src in source_artifacts:
        copy_art = Artifact(
            volume_id=target_run.volume_id,
            run_id=target_run.id,
            source_node_execution_id=target_node.id,
            output_port=src.output_port,
            artifact_type=src.artifact_type,
            storage_key=src.storage_key,
            preview_storage_key=src.preview_storage_key,
            sha256=src.sha256,
            size_bytes=src.size_bytes,
            artifact_metadata=dict(src.artifact_metadata) if src.artifact_metadata else None,
        )
        db.add(copy_art)
        cloned.append(copy_art)
    db.flush()
    return cloned
