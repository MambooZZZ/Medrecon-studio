"""Unified report ViewModel builder and synchronous self-contained offline HTML report generator."""

from __future__ import annotations

import base64
import json
import shutil
import urllib.parse
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import status
from jinja2 import Environment, FileSystemLoader, select_autoescape
from medrecon_engine.core.io import compute_sha256
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.core.storage import StorageBackend
from app.models.artifact import Artifact
from app.models.clinical import ClinicalRecord
from app.models.evaluation import EvaluationComparison
from app.models.governance import ReviewComment, ReviewTask
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.volume import ArtifactRead
from app.services.audit_service import record_audit_log
from app.services.setting_service import get_report_org_title

_TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "templates"
_JINJA_ENV = Environment(
    loader=FileSystemLoader(str(_TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)

CLINICAL_DISCLAIMER = (
    "本三维模型、几何指标及重建质控预检结果仅用于影像后处理质控、科研复现、教学与术前规划参考，"
    "不构成医疗器械诊断或临床治疗决策；对外交付或用于人体相关场景前须经具备资质的人员结合原始 CT 核验。"
)

_STATUS_META: dict[str, tuple[str, str]] = {
    "PENDING": ("待调度", "pill-muted"),
    "QUEUED": ("排队中", "pill-info"),
    "RUNNING": ("运行中", "pill-info"),
    "CANCELLING": ("取消中", "pill-warn"),
    "SUCCEEDED": ("已完成", "pill-ok"),
    "FAILED": ("失败", "pill-err"),
    "CANCELLED": ("已取消", "pill-warn"),
    "SKIPPED": ("已跳过", "pill-muted"),
}

_REVIEW_STATUS_META: dict[str, tuple[str, str]] = {
    "PENDING_REVIEW": ("待审阅", "pill-warn"),
    "IN_REVIEW": ("审阅中", "pill-info"),
    "REWORK_REQUIRED": ("需返工", "pill-err"),
    "APPROVED": ("已签收定稿", "pill-ok"),
}

_DEFECT_TYPE_LABELS: dict[str, str] = {
    "TABLE_RESIDUAL": "检查床残留",
    "HOLE": "表面孔洞",
    "VESSEL_LEAK": "血管/软组织误连",
    "OFFSET": "空间偏移",
    "OTHER": "其他缺陷",
}

_SEVERITY_LABELS: dict[str, tuple[str, str]] = {
    "MINOR": ("轻微提示", "pill-info"),
    "MAJOR_REWORK": ("必须返工", "pill-err"),
}


def _fmt_duration(ms: Any) -> str:
    if not isinstance(ms, (int, float)):
        return "—"
    if ms < 1000:
        return f"{round(ms)} ms"
    return f"{ms / 1000.0:.2f} s"


def _build_watermark_svg_encoded(text: str) -> str:
    escaped = (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="380" height="200">'
        '<text x="190" y="100" text-anchor="middle" fill="#0f172a" '
        'font-family="sans-serif" font-size="14" transform="rotate(-24 190 100)">'
        f"{escaped}</text></svg>"
    )
    return urllib.parse.quote(svg, safe="")


def _resolve_linked_clinical_record(db: Session, run: PipelineRun) -> ClinicalRecord | None:
    record = db.execute(
        select(ClinicalRecord)
        .where(
            ClinicalRecord.deleted_at.is_(None),
            ClinicalRecord.primary_run_id == run.id,
        )
        .order_by(ClinicalRecord.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if record is not None:
        return record
    return db.execute(
        select(ClinicalRecord)
        .where(
            ClinicalRecord.deleted_at.is_(None),
            ClinicalRecord.volume_id == run.volume_id,
            ClinicalRecord.reference_plan.is_not(None),
        )
        .order_by(ClinicalRecord.updated_at.desc())
        .limit(1)
    ).scalar_one_or_none()


def _build_precheck_context(record: ClinicalRecord | None) -> dict[str, Any] | None:
    if record is None:
        return None
    ref = record.reference_plan if isinstance(record.reference_plan, dict) else None
    rule_plan = ref.get("rule_plan") if isinstance(ref, dict) and isinstance(ref.get("rule_plan"), dict) else None
    grade = str(rule_plan.get("severity_grade") or "") if rule_plan else ""
    grade_pill = "pill-muted"
    if grade in ("PASS", "READY"):
        grade_pill = "pill-ok"
    elif grade in ("WARN", "PARTIAL"):
        grade_pill = "pill-warn"
    elif grade in ("BLOCK", "INCOMPLETE"):
        grade_pill = "pill-err"

    return {
        "record_no": record.record_no,
        "anatomy_region": record.anatomy_region,
        "clinical_purpose": record.clinical_purpose,
        "priority": "加急" if record.priority == "URGENT" else "常规",
        "status": record.status,
        "findings_markdown": record.findings_markdown,
        "has_plan": rule_plan is not None,
        "scale_type": ref.get("scale_type") if ref else None,
        "scale_label": (
            "交付质控预检"
            if ref and ref.get("scale_type") == "recon_qc_precheck"
            else ("科研复现预检" if ref and ref.get("scale_type") == "benchmark_protocol" else (ref.get("scale_type") if ref else None))
        ),
        "severity_grade": grade or "—",
        "grade_pill": grade_pill,
        "summary": str(rule_plan.get("summary") or "") if rule_plan else "",
        "recommendations": list(rule_plan.get("action_items") or rule_plan.get("recommendations") or []) if rule_plan else [],
        "warnings": list(rule_plan.get("risk_flags") or rule_plan.get("warnings") or []) if rule_plan else [],
    }


def _build_review_context(db: Session, run: PipelineRun) -> dict[str, Any] | None:
    latest_task = db.execute(
        select(ReviewTask)
        .where(ReviewTask.run_id == run.id)
        .order_by(ReviewTask.round_no.desc(), ReviewTask.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()
    if latest_task is None:
        return None

    comments = list(
        db.execute(
            select(ReviewComment)
            .where(ReviewComment.review_task_id == latest_task.id)
            .order_by(ReviewComment.created_at.asc())
        )
        .scalars()
        .all()
    )
    user_ids = {latest_task.submitted_by, latest_task.assignee_id}
    if latest_task.reviewed_by:
        user_ids.add(latest_task.reviewed_by)
    for c in comments:
        user_ids.add(c.author_id)
    user_map = {
        u.id: (u.display_name or u.username)
        for u in db.execute(select(User).where(User.id.in_(user_ids))).scalars().all()
    }

    st_label, st_pill = _REVIEW_STATUS_META.get(latest_task.status, (latest_task.status, "pill-muted"))
    comment_rows = []
    for c in comments:
        sev_label, sev_pill = _SEVERITY_LABELS.get(c.severity, (c.severity, "pill-muted"))
        coords_text = "—"
        if isinstance(c.ras_coords, list) and len(c.ras_coords) == 3:
            coords_text = f"({c.ras_coords[0]:.2f}, {c.ras_coords[1]:.2f}, {c.ras_coords[2]:.2f}) mm"
        comment_rows.append(
            {
                "defect_label": _DEFECT_TYPE_LABELS.get(c.defect_type, c.defect_type),
                "severity_label": sev_label,
                "severity_pill": sev_pill,
                "ras_coords_text": coords_text,
                "content": c.content,
                "author_name": user_map.get(c.author_id, "—"),
                "created_at": c.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            }
        )

    return {
        "round_no": latest_task.round_no,
        "status": latest_task.status,
        "status_label": st_label,
        "pill_class": st_pill,
        "submitted_by_name": user_map.get(latest_task.submitted_by, "—"),
        "assignee_name": user_map.get(latest_task.assignee_id, "—"),
        "reviewed_by_name": user_map.get(latest_task.reviewed_by, "—") if latest_task.reviewed_by else "待签核",
        "reviewed_at": latest_task.reviewed_at.strftime("%Y-%m-%d %H:%M:%S UTC") if latest_task.reviewed_at else "—",
        "decision_note": latest_task.decision_note or "—",
        "comments": comment_rows,
    }


def build_report_context(
    db: Session,
    storage: StorageBackend,
    *,
    run: PipelineRun,
    volume: Volume,
    current_user: User,
) -> dict[str, Any]:
    """Assemble the unified report ViewModel (geometry, DAG, evals, screenshots, QC precheck, Gate 2 review)."""
    nodes = list(
        db.execute(select(NodeExecution).where(NodeExecution.run_id == run.id)).scalars().all()
    )
    snapshot_order = [
        n["id"]
        for n in (run.dag_snapshot or {}).get("nodes", [])
        if isinstance(n, dict) and n.get("type") == "operator" and n.get("id")
    ]
    order_idx = {nid: idx for idx, nid in enumerate(snapshot_order)}
    nodes_sorted = sorted(nodes, key=lambda n: (order_idx.get(n.node_id, 9999), n.node_id))

    artifacts = list(
        db.execute(
            select(Artifact).where(Artifact.run_id == run.id).order_by(Artifact.created_at.asc())
        )
        .scalars()
        .all()
    )
    run_art_ids = [a.id for a in artifacts]

    mask_vol: float | None = None
    pre_decim_vol: float | None = None
    area_cm2: float | None = None
    face_before: int | None = None
    face_after: int | None = None
    for a in artifacts:
        meta = a.artifact_metadata or {}
        if a.artifact_type == "MASK_LABEL" and isinstance(meta.get("mask_volume_cm3"), (int, float)):
            mask_vol = float(meta["mask_volume_cm3"])
        elif a.artifact_type == "MESH_STL":
            if isinstance(meta.get("surface_area_cm2"), (int, float)):
                area_cm2 = float(meta["surface_area_cm2"])
            if isinstance(meta.get("face_count"), int):
                face_after = meta["face_count"]
        elif a.artifact_type == "METRICS_JSON":
            if isinstance(meta.get("pre_decimation_volume_cm3"), (int, float)):
                pre_decim_vol = float(meta["pre_decimation_volume_cm3"])
            if isinstance(meta.get("face_count_before"), int):
                face_before = meta["face_count_before"]
            if isinstance(meta.get("face_count_after"), int):
                face_after = meta["face_count_after"]
            if isinstance(meta.get("surface_area_cm2"), (int, float)):
                area_cm2 = float(meta["surface_area_cm2"])

    faces_text = (
        f"{face_before:,} → {face_after:,}"
        if face_before is not None and face_after is not None
        else (f"{face_after:,}" if face_after is not None else "—")
    )
    geometry = {
        "mask_volume_text": f"{mask_vol:.2f} cm³" if mask_vol is not None else "—",
        "pre_decimation_volume_text": f"{pre_decim_vol:.2f} cm³" if pre_decim_vol is not None else "—",
        "surface_area_text": f"{area_cm2:.1f} cm²" if area_cm2 is not None else "—",
        "faces_text": faces_text,
    }

    screenshots: list[dict[str, str]] = []
    for a in artifacts:
        if a.artifact_type != "SCREENSHOT_PNG":
            continue
        try:
            abs_path = storage.resolve_path(a.storage_key)
            if not abs_path.is_file():
                continue
            b64 = base64.b64encode(abs_path.read_bytes()).decode("ascii")
        except Exception:
            continue
        meta = a.artifact_metadata or {}
        screenshots.append(
            {
                "b64": b64,
                "caption": str(meta.get("caption") or f"阅片截图 #{len(screenshots) + 1}"),
                "view_mode": str(meta.get("view_mode") or ""),
                "created_at": a.created_at.strftime("%Y-%m-%d %H:%M:%S"),
            }
        )

    eval_items: list[dict[str, str]] = []
    if run_art_ids:
        eval_rows = list(
            db.execute(
                select(EvaluationComparison)
                .where(
                    or_(
                        EvaluationComparison.baseline_artifact_id.in_(run_art_ids),
                        EvaluationComparison.candidate_artifact_id.in_(run_art_ids),
                    )
                )
                .order_by(EvaluationComparison.created_at.desc())
            )
            .scalars()
            .all()
        )
        for ev in eval_rows:
            st_label, st_pill = _STATUS_META.get(ev.status, (ev.status, "pill-muted"))
            m = ev.metrics or {}
            if m.get("comparison_type") == "MASK_LABEL":
                summary = (
                    f"Dice={m.get('dice', '—')} | IoU={m.get('iou', '—')} | "
                    f"ΔV={m.get('volume_diff_cm3', '—')} cm³"
                )
            elif m.get("comparison_type") == "MESH_STL":
                summary = (
                    f"ΔArea={m.get('surface_area_diff_cm2', '—')} cm² | "
                    f"ΔFaces={m.get('face_count_diff', '—')} | "
                    f"ΔV={m.get('volume_diff_cm3', '—')} cm³"
                )
            else:
                summary = ev.error_message or "—"
            eval_items.append(
                {
                    "name": ev.name,
                    "type": str(m.get("comparison_type") or "—"),
                    "pair_label": f"{str(ev.baseline_artifact_id)[:8]} vs {str(ev.candidate_artifact_id)[:8]}",
                    "status_label": st_label,
                    "pill_class": st_pill,
                    "summary": summary,
                }
            )

    spatial = volume.spatial_meta or {}
    deid = volume.deid_report or {}
    run_status_label, _ = _STATUS_META.get(run.status, (run.status, "pill-muted"))
    now = datetime.now(UTC)
    generated_at = now.strftime("%Y-%m-%d %H:%M:%S UTC")

    node_rows = []
    for n in nodes_sorted:
        st_label, st_pill = _STATUS_META.get(n.status, (n.status, "pill-muted"))
        node_rows.append(
            {
                "node_id": n.node_id,
                "operator_id": n.operator_id,
                "operator_version": n.operator_version,
                "status_label": st_label,
                "pill_class": st_pill,
                "cache_hit": n.cache_hit,
                "duration_text": _fmt_duration((n.metrics or {}).get("duration_ms")),
                "params_json": json.dumps(n.params or {}, ensure_ascii=False, sort_keys=True),
            }
        )

    linked_record = _resolve_linked_clinical_record(db, run)
    precheck_ctx = _build_precheck_context(linked_record)
    review_ctx = _build_review_context(db, run)
    org_title = get_report_org_title(db)
    watermark_text = f"内部临床参考 · {current_user.username} · {now.strftime('%Y-%m-%d %H:%M')}"

    return {
        "org_title": org_title,
        "volume_code": volume.code,
        "run_id_short": str(run.id)[:8],
        "run_status_label": run_status_label,
        "exported_by": current_user.username,
        "generated_at": generated_at,
        "watermark_svg_encoded": _build_watermark_svg_encoded(watermark_text),
        "source_format": volume.source_format,
        "modality": volume.modality,
        "orientation_codes": spatial.get("orientation_codes", "RAS"),
        "shape_text": "×".join(str(x) for x in spatial.get("shape", [])) or "—",
        "spacing_text": ", ".join(str(x) for x in spatial.get("spacing_mm", [])) or "—",
        "hu_range_text": f"[{spatial.get('hu_min', '—')}, {spatial.get('hu_max', '—')}] HU",
        "hu_valid": bool(spatial.get("hu_valid", False)),
        "deid_profile": str(deid.get("profile") or "头字段清理与 RAS+ 规范化"),
        "stripped_count": int(deid.get("stripped_header_field_count", 0)),
        "private_removed": deid.get("private_tags_removed_total"),
        "date_shift_days": deid.get("date_shift_days"),
        "skipped_series_count": len(deid.get("skipped_series") or []),
        "deid_warnings": list(deid.get("warnings") or []),
        "geometry": geometry,
        "cache_hit_count": sum(1 for n in nodes_sorted if n.cache_hit),
        "parent_run_id": str(run.parent_run_id)[:8] if run.parent_run_id else None,
        "nodes": node_rows,
        "evaluations": eval_items,
        "screenshots": screenshots,
        "precheck": precheck_ctx,
        "review": review_ctx,
        "disclaimer": CLINICAL_DISCLAIMER,
    }


def generate_run_html_report(
    db: Session,
    storage: StorageBackend,
    *,
    run_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> ArtifactRead:
    run = db.execute(
        select(PipelineRun).where(PipelineRun.id == run_id, PipelineRun.deleted_at.is_(None))
    ).scalar_one_or_none()
    if run is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="RUN_NOT_FOUND",
            message="未找到指定的重建运行记录",
        )
    volume = db.get(Volume, run.volume_id)
    if volume is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="VOLUME_NOT_FOUND",
            message="未找到关联的病例体数据",
        )

    context = build_report_context(
        db,
        storage,
        run=run,
        volume=volume,
        current_user=current_user,
    )
    template = _JINJA_ENV.get_template("run_report.html")
    html = template.render(**context)

    art_id = uuid.uuid4()
    work_dir = storage.make_temp_work_dir(prefix=f"rep_{run_id.hex[:8]}_")
    local_html = work_dir / f"report_{art_id.hex[:8]}.html"
    try:
        local_html.write_text(html, encoding="utf-8")
        sha = compute_sha256(local_html)
        size_bytes = local_html.stat().st_size
        dest_key = storage.put_file_atomic(local_html, f"reports/{run.id}/report_{art_id.hex[:8]}.html")
        art = Artifact(
            id=art_id,
            volume_id=run.volume_id,
            run_id=run.id,
            source_node_execution_id=None,
            output_port="report",
            artifact_type="REPORT_HTML",
            storage_key=dest_key,
            preview_storage_key=None,
            sha256=sha,
            size_bytes=size_bytes,
            artifact_metadata={
                "format": "html",
                "screenshot_count": len(context["screenshots"]),
                "evaluation_count": len(context["evaluations"]),
                "has_precheck": bool(context["precheck"] and context["precheck"]["has_plan"]),
                "review_status": context["review"]["status"] if context["review"] else "NONE",
                "generated_by": current_user.username,
            },
        )
        db.add(art)
        record_audit_log(
            db,
            action="REPORT_GENERATED",
            resource_type="artifact",
            user_id=current_user.id,
            resource_id=str(art.id),
            detail={
                "run_id": str(run.id),
                "format": "html",
                "screenshot_count": len(context["screenshots"]),
                "review_status": context["review"]["status"] if context["review"] else "NONE",
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(art)
        return ArtifactRead.model_validate(art)
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
