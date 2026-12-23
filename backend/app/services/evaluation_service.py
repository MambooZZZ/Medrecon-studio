"""Evaluation comparison service (creation, validation, listing, and detail enrichment)."""

from __future__ import annotations

import csv
import io
import uuid

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.logging import get_logger
from app.models.artifact import Artifact
from app.models.evaluation import EvaluationComparison
from app.models.pipeline import NodeExecution
from app.models.user import User
from app.models.volume import Volume
from app.schemas.evaluation import (
    EvaluationArtifactSummary,
    EvaluationCreate,
    EvaluationRead,
)
from app.services.audit_service import record_audit_log
from app.services.project_service import ensure_project_access, visible_project_condition

logger = get_logger(__name__)

_SUPPORTED_EVAL_TYPES = frozenset({"MASK_LABEL", "MESH_STL"})


def _build_artifact_summary(
    art: Artifact | None,
    node_key_map: dict[uuid.UUID, str],
) -> EvaluationArtifactSummary | None:
    if art is None:
        return None
    if art.run_id is None and art.output_port == "gt":
        label = "参考掩码 (GT)"
    elif art.source_node_execution_id and art.source_node_execution_id in node_key_map:
        run_tag = str(art.run_id)[:8] if art.run_id else "vol"
        label = f"Run {run_tag} · {node_key_map[art.source_node_execution_id]}.{art.output_port}"
    else:
        run_tag = str(art.run_id)[:8] if art.run_id else "vol"
        label = f"{run_tag} · {art.output_port}"

    return EvaluationArtifactSummary(
        id=art.id,
        volume_id=art.volume_id,
        run_id=art.run_id,
        output_port=art.output_port,
        artifact_type=art.artifact_type,
        size_bytes=art.size_bytes,
        has_preview=bool(art.preview_storage_key),
        label=label,
    )


def _enrich_evaluations(db: Session, rows: list[EvaluationComparison]) -> list[EvaluationRead]:
    if not rows:
        return []
    art_ids = {r.baseline_artifact_id for r in rows} | {r.candidate_artifact_id for r in rows}
    arts = list(db.execute(select(Artifact).where(Artifact.id.in_(art_ids))).scalars().all())
    art_map = {a.id: a for a in arts}

    node_exec_ids = {
        a.source_node_execution_id for a in arts if a.source_node_execution_id is not None
    }
    node_key_map: dict[uuid.UUID, str] = {}
    if node_exec_ids:
        pairs = db.execute(
            select(NodeExecution.id, NodeExecution.node_id).where(NodeExecution.id.in_(node_exec_ids))
        ).all()
        node_key_map = {nid: nkey for nid, nkey in pairs}

    out: list[EvaluationRead] = []
    for row in rows:
        base = EvaluationRead.model_validate(row)
        out.append(
            base.model_copy(
                update={
                    "baseline_artifact": _build_artifact_summary(
                        art_map.get(row.baseline_artifact_id), node_key_map
                    ),
                    "candidate_artifact": _build_artifact_summary(
                        art_map.get(row.candidate_artifact_id), node_key_map
                    ),
                }
            )
        )
    return out


def create_evaluation(
    db: Session,
    *,
    payload: EvaluationCreate,
    current_user: User,
    ip_address: str | None = None,
) -> EvaluationRead:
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

    base_art = db.get(Artifact, payload.baseline_artifact_id)
    cand_art = db.get(Artifact, payload.candidate_artifact_id)
    if base_art is None or cand_art is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="ARTIFACT_NOT_FOUND",
            message="指定的基线或候选产物不存在",
        )

    if (
        base_art.volume_id != payload.volume_id
        or cand_art.volume_id != payload.volume_id
        or base_art.volume_id != cand_art.volume_id
    ):
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_EVALUATION_PAIR",
            message="对比双方产物必须归属同一病例（volume_id）",
        )
    if base_art.artifact_type != cand_art.artifact_type:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_EVALUATION_PAIR",
            message="对比双方产物类型必须一致（同为 MASK_LABEL 或同为 MESH_STL）",
            detail={
                "baseline_type": base_art.artifact_type,
                "candidate_type": cand_art.artifact_type,
            },
        )
    if base_art.artifact_type not in _SUPPORTED_EVAL_TYPES:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_EVALUATION_PAIR",
            message=f"暂不支持对产物类型 {base_art.artifact_type} 进行量化对比",
        )

    params = {
        "baseline_labels": payload.baseline_labels or None,
        "candidate_labels": payload.candidate_labels or None,
    }
    comp = EvaluationComparison(
        id=uuid.uuid4(),
        volume_id=payload.volume_id,
        name=payload.name.strip(),
        baseline_artifact_id=base_art.id,
        candidate_artifact_id=cand_art.id,
        params=params,
        status="QUEUED",
        created_by=current_user.id,
    )
    db.add(comp)
    record_audit_log(
        db,
        action="EVALUATION_CREATED",
        resource_type="evaluation",
        user_id=current_user.id,
        resource_id=str(comp.id),
        detail={
            "volume_id": str(payload.volume_id),
            "artifact_type": base_art.artifact_type,
        },
        ip_address=ip_address,
    )
    db.commit()
    db.refresh(comp)

    from app.workers.tasks_eval import run_evaluation_comparison

    try:
        run_evaluation_comparison.apply_async(
            args=[str(comp.id)],
            queue="q_compute",
            task_id=f"eval-{comp.id}",
        )
    except Exception as exc:
        logger.error("Failed to dispatch evaluation %s: %s", comp.id, type(exc).__name__)
        comp.status = "FAILED"
        comp.error_message = "异步计算队列暂不可用，对比任务投递失败"
        db.commit()
        db.refresh(comp)

    return _enrich_evaluations(db, [comp])[0]


def list_evaluations(
    db: Session,
    *,
    volume_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    current_user: User | None = None,
    page: int = 1,
    size: int = 20,
    ip_address: str | None = None,
) -> tuple[list[EvaluationRead], int]:
    vol_filters = [Volume.deleted_at.is_(None)]
    if project_id is not None:
        if current_user is not None:
            ensure_project_access(
                db,
                current_user,
                project_id,
                ip_address=ip_address,
                resource_type="evaluation_list",
                resource_id=project_id,
            )
        vol_filters.append(Volume.project_id == project_id)
    elif current_user is not None:
        vis = visible_project_condition(current_user, Volume.project_id)
        if vis is not None:
            vol_filters.append(vis)

    visible_vol_ids = select(Volume.id).where(*vol_filters)
    filters = [EvaluationComparison.volume_id.in_(visible_vol_ids)]
    if volume_id is not None:
        filters.append(EvaluationComparison.volume_id == volume_id)

    total = int(db.execute(select(func.count(EvaluationComparison.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(EvaluationComparison)
            .where(*filters)
            .order_by(EvaluationComparison.created_at.desc())
            .offset((page - 1) * size)
            .limit(size)
        )
        .scalars()
        .all()
    )
    return _enrich_evaluations(db, rows), total


def export_evaluations_csv(
    db: Session,
    *,
    current_user: User,
    project_id: uuid.UUID | None = None,
    volume_id: uuid.UUID | None = None,
    ip_address: str | None = None,
) -> tuple[bytes, int]:
    """Export accessible quantitative evaluation records as UTF-8 BOM CSV with export audit."""
    items, _ = list_evaluations(
        db,
        volume_id=volume_id,
        project_id=project_id,
        current_user=current_user,
        page=1,
        size=1000,
        ip_address=ip_address,
    )
    vol_ids = {item.volume_id for item in items}
    vol_map = (
        dict(db.execute(select(Volume.id, Volume.code).where(Volume.id.in_(vol_ids))).all())
        if vol_ids
        else {}
    )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "对比ID",
            "对比名称",
            "病例编号",
            "对比类型",
            "状态",
            "基线产物",
            "候选产物",
            "3D Dice",
            "3D IoU",
            "基线体积(cm3)",
            "候选体积(cm3)",
            "体积差(cm3)",
            "表面积差(cm2)",
            "面数差",
            "创建时间",
        ]
    )
    for item in items:
        m = item.metrics or {}
        writer.writerow(
            [
                str(item.id),
                item.name,
                vol_map.get(item.volume_id, str(item.volume_id)[:8]),
                m.get("comparison_type") or (item.baseline_artifact.artifact_type if item.baseline_artifact else ""),
                item.status,
                item.baseline_artifact.label if item.baseline_artifact else str(item.baseline_artifact_id)[:8],
                item.candidate_artifact.label if item.candidate_artifact else str(item.candidate_artifact_id)[:8],
                m.get("dice", ""),
                m.get("iou", ""),
                m.get("baseline_volume_cm3", ""),
                m.get("candidate_volume_cm3", ""),
                m.get("volume_diff_cm3", ""),
                m.get("surface_area_diff_cm2", ""),
                m.get("face_count_diff", ""),
                item.created_at.isoformat(),
            ]
        )

    record_audit_log(
        db,
        action="EXPORT_EVALUATIONS_CSV",
        resource_type="evaluation",
        user_id=current_user.id,
        resource_id=str(volume_id or project_id or "all"),
        detail={
            "row_count": len(items),
            "project_id": str(project_id) if project_id else None,
            "volume_id": str(volume_id) if volume_id else None,
        },
        ip_address=ip_address,
    )
    db.commit()
    return ("\ufeff" + buf.getvalue()).encode("utf-8"), len(items)


def get_evaluation_detail(
    db: Session,
    evaluation_id: uuid.UUID,
    *,
    current_user: User | None = None,
    ip_address: str | None = None,
) -> EvaluationRead:
    comp = db.get(EvaluationComparison, evaluation_id)
    if comp is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="EVALUATION_NOT_FOUND",
            message="未找到指定的对比评测记录",
        )
    if current_user is not None:
        vol = db.get(Volume, comp.volume_id)
        if vol is not None:
            ensure_project_access(
                db,
                current_user,
                vol.project_id,
                ip_address=ip_address,
                resource_type="evaluation",
                resource_id=comp.id,
            )
    return _enrich_evaluations(db, [comp])[0]
