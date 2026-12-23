"""Synchronous self-contained offline HTML report generator (Jinja2 + Base64 inline PNG)."""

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
from app.models.evaluation import EvaluationComparison
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.schemas.volume import ArtifactRead
from app.services.audit_service import record_audit_log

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

    # Collect geometry summary from latest mask, mesh, and export metrics artifacts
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

    # Embed SCREENSHOT_PNG artifacts as Base64 data URIs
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

    # Fetch related evaluation comparisons touching any artifact from this Run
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

    watermark_text = f"内部临床参考 · {current_user.username} · {now.strftime('%Y-%m-%d %H:%M')}"
    template = _JINJA_ENV.get_template("run_report.html")
    html = template.render(
        volume_code=volume.code,
        run_id_short=str(run.id)[:8],
        run_status_label=run_status_label,
        exported_by=current_user.username,
        generated_at=generated_at,
        watermark_svg_encoded=_build_watermark_svg_encoded(watermark_text),
        source_format=volume.source_format,
        modality=volume.modality,
        orientation_codes=spatial.get("orientation_codes", "RAS"),
        shape_text="×".join(str(x) for x in spatial.get("shape", [])) or "—",
        spacing_text=", ".join(str(x) for x in spatial.get("spacing_mm", [])) or "—",
        hu_range_text=f"[{spatial.get('hu_min', '—')}, {spatial.get('hu_max', '—')}] HU",
        hu_valid=bool(spatial.get("hu_valid", False)),
        deid_profile=str(deid.get("profile") or "头字段清理与 RAS+ 规范化"),
        stripped_count=int(deid.get("stripped_header_field_count", 0)),
        private_removed=deid.get("private_tags_removed_total"),
        date_shift_days=deid.get("date_shift_days"),
        skipped_series_count=len(deid.get("skipped_series") or []),
        deid_warnings=list(deid.get("warnings") or []),
        geometry=geometry,
        cache_hit_count=sum(1 for n in nodes_sorted if n.cache_hit),
        parent_run_id=str(run.parent_run_id)[:8] if run.parent_run_id else None,
        nodes=node_rows,
        evaluations=eval_items,
        screenshots=screenshots,
        disclaimer=CLINICAL_DISCLAIMER,
    )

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
                "screenshot_count": len(screenshots),
                "evaluation_count": len(eval_items),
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
                "screenshot_count": len(screenshots),
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(art)
        return ArtifactRead.model_validate(art)
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
