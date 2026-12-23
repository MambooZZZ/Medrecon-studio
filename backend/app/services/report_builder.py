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
                "abs_path": str(abs_path),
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
        "watermark_text": watermark_text,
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


def _add_kv_table(doc: Any, rows: list[tuple[str, str]]) -> None:
    table = doc.add_table(rows=len(rows), cols=2)
    table.style = "Table Grid"
    for idx, (label, value) in enumerate(rows):
        c0, c1 = table.rows[idx].cells
        p0 = c0.paragraphs[0]
        r0 = p0.add_run(label)
        r0.bold = True
        c1.paragraphs[0].text = value


def generate_run_docx_report(
    db: Session,
    storage: StorageBackend,
    *,
    run_id: uuid.UUID,
    current_user: User,
    ip_address: str | None = None,
) -> ArtifactRead:
    """Generate a structured Word (.docx) QC report reusing build_report_context."""
    from docx import Document
    from docx.shared import Inches, Pt, RGBColor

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

    ctx = build_report_context(
        db,
        storage,
        run=run,
        volume=volume,
        current_user=current_user,
    )

    doc = Document()

    # Running header watermark banner (internal reference + exporter + timestamp)
    for section in doc.sections:
        hp = section.header.paragraphs[0]
        hrun = hp.add_run(ctx["watermark_text"])
        hrun.font.size = Pt(8.5)
        hrun.font.color.rgb = RGBColor(0x64, 0x74, 0x8B)
        fp = section.footer.paragraphs[0]
        frun = fp.add_run(f"{ctx['org_title']} · {ctx['watermark_text']}")
        frun.font.size = Pt(8)
        frun.font.color.rgb = RGBColor(0x94, 0xA3, 0xB8)

    title_p = doc.add_heading(f"{ctx['org_title']} · 三维重建质控报告", level=0)
    if title_p.runs:
        title_p.runs[0].font.color.rgb = RGBColor(0x03, 0x69, 0xA1)

    meta_p = doc.add_paragraph(
        f"病例编号：{ctx['volume_code']}  |  运行标识：{ctx['run_id_short']}（{ctx['run_status_label']}）  |  "
        f"导出人员：{ctx['exported_by']}  |  生成时间：{ctx['generated_at']}"
    )
    if meta_p.runs:
        meta_p.runs[0].font.size = Pt(9.5)
        meta_p.runs[0].font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    # 1. Volume & De-identification summary
    doc.add_heading("1. 病例与脱敏摘要", level=1)
    vol_rows = [
        ("数据格式 / 模态", f"{ctx['source_format']} / {ctx['modality']}"),
        ("空间坐标系", f"{ctx['orientation_codes']} (mm)"),
        ("体素尺寸", ctx["shape_text"]),
        ("物理间距 (mm)", ctx["spacing_text"]),
        ("HU 范围与校验", f"{ctx['hu_range_text']}（{'有效 HU 刻度' if ctx['hu_valid'] else '疑似非真实 HU'}）"),
        ("脱敏策略", ctx["deid_profile"]),
        (
            "清理头字段 / 私有标签",
            f"{ctx['stripped_count']} 项头字段"
            + (f" / {ctx['private_removed']} 个私有标签" if ctx["private_removed"] is not None else ""),
        ),
    ]
    if ctx["date_shift_days"] is not None:
        vol_rows.append(("临床日期偏移 / 忽略辅助序列", f"{ctx['date_shift_days']} 天 / {ctx['skipped_series_count']} 个"))
    _add_kv_table(doc, vol_rows)

    # 2. Geometry metrics
    doc.add_heading("2. 重建几何计量指标", level=1)
    geom = ctx["geometry"]
    _add_kv_table(
        doc,
        [
            ("掩码物理体积", geom["mask_volume_text"]),
            ("抽稀前水密体积", geom["pre_decimation_volume_text"]),
            ("网格表面积", geom["surface_area_text"]),
            ("三角面数变化", geom["faces_text"]),
        ],
    )

    # 3. DAG nodes
    doc.add_heading("3. 流水线 DAG 节点执行与参数快照", level=1)
    doc.add_paragraph(
        f"节点缓存命中：{ctx['cache_hit_count']}/{len(ctx['nodes'])}"
        + (f"  |  重跑来源 Run：{ctx['parent_run_id']}" if ctx["parent_run_id"] else "")
    )
    node_table = doc.add_table(rows=1 + len(ctx["nodes"]), cols=5)
    node_table.style = "Table Grid"
    headers = ["节点 ID", "算子与版本", "状态", "耗时 / 缓存", "冻结参数快照"]
    for idx, h in enumerate(headers):
        r = node_table.rows[0].cells[idx].paragraphs[0].add_run(h)
        r.bold = True
    for r_idx, n in enumerate(ctx["nodes"], start=1):
        cells = node_table.rows[r_idx].cells
        cells[0].text = n["node_id"]
        cells[1].text = f"{n['operator_id']} v{n['operator_version']}"
        cells[2].text = n["status_label"]
        cells[3].text = "缓存 0 ms" if n["cache_hit"] else n["duration_text"]
        cells[4].text = n["params_json"]

    # 4. Evaluations
    if ctx["evaluations"]:
        doc.add_heading("4. 关联 3D 量化对比评测指标", level=1)
        ev_table = doc.add_table(rows=1 + len(ctx["evaluations"]), cols=5)
        ev_table.style = "Table Grid"
        for idx, h in enumerate(["对比名称", "类型", "基线 / 候选", "状态", "核心指标摘要"]):
            ev_table.rows[0].cells[idx].paragraphs[0].add_run(h).bold = True
        for r_idx, ev in enumerate(ctx["evaluations"], start=1):
            cells = ev_table.rows[r_idx].cells
            cells[0].text = ev["name"]
            cells[1].text = ev["type"]
            cells[2].text = ev["pair_label"]
            cells[3].text = ev["status_label"]
            cells[4].text = ev["summary"]

    # 5. Linked clinical record & QC precheck
    if ctx["precheck"]:
        pre = ctx["precheck"]
        doc.add_heading("关联重建委托单与离线质控预检结果", level=1)
        pre_rows = [
            ("委托单号", pre["record_no"]),
            ("部位 / 优先级", f"{pre['anatomy_region']}（{pre['priority']}）"),
            ("重建用途", pre["clinical_purpose"]),
            (
                "预检模式 / 结论",
                f"{pre['scale_label']} · {pre['severity_grade']}" if pre["has_plan"] else "尚未生成预检",
            ),
        ]
        if pre["has_plan"] and pre["summary"]:
            pre_rows.append(("预检摘要", pre["summary"]))
        if pre["recommendations"]:
            pre_rows.append(("建议动作", "\n".join(f"- {x}" for x in pre["recommendations"])))
        _add_kv_table(doc, pre_rows)

    # 6. Gate 2 QC review verdict & RAS comments
    if ctx["review"]:
        rev = ctx["review"]
        doc.add_heading("门禁二质控审阅签核结论", level=1)
        _add_kv_table(
            doc,
            [
                ("审阅轮次 / 状态", f"第 {rev['round_no']} 轮 · {rev['status_label']}"),
                ("提审人 / 指派审阅员", f"{rev['submitted_by_name']} / {rev['assignee_name']}"),
                ("签核人 / 时间", f"{rev['reviewed_by_name']} · {rev['reviewed_at']}"),
                ("签核意见", rev["decision_note"]),
            ],
        )
        if rev["comments"]:
            doc.add_paragraph("缺陷批注明细：")
            ct = doc.add_table(rows=1 + len(rev["comments"]), cols=5)
            ct.style = "Table Grid"
            for idx, h in enumerate(["缺陷分类", "严重度", "RAS 空间坐标", "批注内容", "登记人"]):
                ct.rows[0].cells[idx].paragraphs[0].add_run(h).bold = True
            for r_idx, c in enumerate(rev["comments"], start=1):
                cells = ct.rows[r_idx].cells
                cells[0].text = c["defect_label"]
                cells[1].text = c["severity_label"]
                cells[2].text = c["ras_coords_text"]
                cells[3].text = c["content"]
                cells[4].text = c["author_name"]

    # 7. Embedded screenshots
    if ctx["screenshots"]:
        doc.add_heading("阅片存档截图", level=1)
        for s in ctx["screenshots"]:
            img_path = Path(s["abs_path"])
            if img_path.is_file():
                try:
                    doc.add_picture(str(img_path), width=Inches(5.4))
                    cap = doc.add_paragraph(
                        f"{s['caption']}"
                        + (f" · {s['view_mode']}" if s["view_mode"] else "")
                        + f" · {s['created_at']}"
                    )
                    if cap.runs:
                        cap.runs[0].font.size = Pt(9)
                        cap.runs[0].font.color.rgb = RGBColor(0x47, 0x55, 0x69)
                except Exception:
                    continue

    # Compliance disclaimer
    doc.add_heading("合规免责声明", level=2)
    dp = doc.add_paragraph(ctx["disclaimer"])
    if dp.runs:
        dp.runs[0].font.size = Pt(9)
        dp.runs[0].font.color.rgb = RGBColor(0x47, 0x55, 0x69)

    art_id = uuid.uuid4()
    work_dir = storage.make_temp_work_dir(prefix=f"repdocx_{run_id.hex[:8]}_")
    local_docx = work_dir / f"report_{art_id.hex[:8]}.docx"
    try:
        doc.save(str(local_docx))
        sha = compute_sha256(local_docx)
        size_bytes = local_docx.stat().st_size
        dest_key = storage.put_file_atomic(
            local_docx, f"reports/{run.id}/report_{art_id.hex[:8]}.docx"
        )
        art = Artifact(
            id=art_id,
            volume_id=run.volume_id,
            run_id=run.id,
            source_node_execution_id=None,
            output_port="report_docx",
            artifact_type="REPORT_DOCX",
            storage_key=dest_key,
            preview_storage_key=None,
            sha256=sha,
            size_bytes=size_bytes,
            artifact_metadata={
                "format": "docx",
                "screenshot_count": len(ctx["screenshots"]),
                "evaluation_count": len(ctx["evaluations"]),
                "has_precheck": bool(ctx["precheck"] and ctx["precheck"]["has_plan"]),
                "review_status": ctx["review"]["status"] if ctx["review"] else "NONE",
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
                "format": "docx",
                "screenshot_count": len(ctx["screenshots"]),
                "review_status": ctx["review"]["status"] if ctx["review"] else "NONE",
            },
            ip_address=ip_address,
        )
        db.commit()
        db.refresh(art)
        return ArtifactRead.model_validate(art)
    finally:
        if work_dir.exists():
            shutil.rmtree(work_dir, ignore_errors=True)
