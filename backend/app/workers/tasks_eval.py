"""Asynchronous 3D mask/mesh quantitative comparison task running on q_compute."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from medrecon_engine.core.exceptions import EngineError
from medrecon_engine.evaluation import evaluate_masks, evaluate_meshes
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.db import get_session_factory
from app.core.logging import get_logger
from app.core.storage import StorageBackend, get_storage
from app.models.artifact import Artifact
from app.models.evaluation import EvaluationComparison
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


def execute_evaluation_comparison(
    evaluation_id_str: str,
    *,
    session_factory: sessionmaker[Session] | None = None,
    storage: StorageBackend | None = None,
) -> str:
    """Compute Dice/IoU/volume/mesh metrics for one EvaluationComparison record."""
    eval_id = uuid.UUID(evaluation_id_str)
    sf = session_factory or get_session_factory()
    st = storage or get_storage()

    with sf() as db:
        comp = db.execute(
            select(EvaluationComparison)
            .where(EvaluationComparison.id == eval_id)
            .with_for_update()
        ).scalar_one_or_none()
        if comp is None:
            return "MISSING"
        if comp.status not in ("QUEUED", "PENDING"):
            return comp.status

        base_art = db.get(Artifact, comp.baseline_artifact_id)
        cand_art = db.get(Artifact, comp.candidate_artifact_id)
        if base_art is None or cand_art is None:
            comp.status = "FAILED"
            comp.error_message = "对比产物不存在"
            comp.finished_at = datetime.now(UTC)
            db.commit()
            return "FAILED"

        comp.status = "RUNNING"
        artifact_type = base_art.artifact_type
        base_key = base_art.storage_key
        cand_key = cand_art.storage_key
        params = dict(comp.params or {})
        db.commit()

    try:
        base_path = st.resolve_path(base_key)
        cand_path = st.resolve_path(cand_key)
        if not base_path.is_file() or not cand_path.is_file():
            raise EngineError(code="FILE_MISSING", message="待对比产物物理文件缺失")

        if artifact_type == "MASK_LABEL":
            metrics = evaluate_masks(
                base_path,
                cand_path,
                baseline_labels=params.get("baseline_labels"),
                candidate_labels=params.get("candidate_labels"),
            )
        elif artifact_type == "MESH_STL":
            metrics = evaluate_meshes(base_path, cand_path)
        else:
            raise EngineError(
                code="INVALID_EVALUATION_PAIR",
                message=f"暂不支持对比产物类型：{artifact_type}",
            )

        with sf() as db:
            comp = db.execute(
                select(EvaluationComparison)
                .where(EvaluationComparison.id == eval_id)
                .with_for_update()
            ).scalar_one_or_none()
            if comp is not None:
                comp.status = "SUCCEEDED"
                comp.metrics = metrics
                comp.error_message = None
                comp.finished_at = datetime.now(UTC)
                db.commit()
        logger.info("Evaluation %s succeeded (%s)", eval_id, artifact_type)
        return "SUCCEEDED"
    except EngineError as exc:
        _mark_eval_failed(sf, eval_id, f"[{exc.code}] {exc.message}")
        return "FAILED"
    except Exception as exc:
        logger.exception("Evaluation %s failed unexpectedly: %s", eval_id, type(exc).__name__)
        _mark_eval_failed(sf, eval_id, "对比评测计算失败，请检查输入产物有效性")
        return "FAILED"


def _mark_eval_failed(session_factory: sessionmaker[Session], eval_id: uuid.UUID, message: str) -> None:
    with session_factory() as db:
        comp = db.execute(
            select(EvaluationComparison)
            .where(EvaluationComparison.id == eval_id)
            .with_for_update()
        ).scalar_one_or_none()
        if comp is not None:
            comp.status = "FAILED"
            comp.error_message = message
            comp.finished_at = datetime.now(UTC)
            db.commit()


@celery_app.task(name="app.workers.tasks_eval.run_evaluation_comparison")
def run_evaluation_comparison(evaluation_id_str: str) -> str:
    return execute_evaluation_comparison(evaluation_id_str)
