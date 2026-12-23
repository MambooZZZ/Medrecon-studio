"""Deterministic offline reconstruction QC & reproducibility rule engine (<50 ms).

Evaluates real volume spatial metadata, pipeline node execution metrics, de-identification
reports, and GT evaluation coverage. Does NOT provide clinical triage, diagnosis, or
treatment decisions (Positioning A: reproducible 3D reconstruction & QC workbench).
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.models.clinical import ClinicalCategory, ClinicalRecord
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.volume import Volume

MANDATORY_DISCLAIMER = (
    "本三维模型、几何指标及重建质控预检结果仅用于影像后处理质控、科研复现、教学与术前规划参考，"
    "不构成医疗器械诊断或临床治疗决策；对外交付或用于人体相关场景前须经具备资质的人员结合原始 CT 核验。"
)

_LEGACY_SCALE_ALIASES = frozenset({"thoracic_bone_preop", "trauma_triage"})


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _to_int(val: Any) -> int | None:
    if val is None or val == "":
        return None
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def _collect_imaging_and_metrics(
    volume: Volume | None,
    primary_run: PipelineRun | None,
    node_executions: list[NodeExecution] | None,
) -> dict[str, Any]:
    highlights: list[str] = []
    warnings: list[str] = []
    blockers: list[str] = []
    facts: dict[str, Any] = {
        "has_volume": volume is not None,
        "volume_ready": False,
        "hu_valid": None,
        "thick_slice_warning": False,
        "anisotropy_ratio": None,
        "has_run": primary_run is not None,
        "run_succeeded": False,
        "is_watertight": None,
        "face_count": None,
        "mask_volume_cm3": None,
        "pre_decimation_volume_cm3": None,
        "cache_hit_ratio": None,
        "has_deid_report": False,
        "deid_date_shift_days": None,
        "deid_skipped_series_count": 0,
    }

    if volume is None:
        highlights.append("尚未绑定影像病例，建议入库并绑定 READY 病例后重新执行质控预检。")
        return {"highlights": highlights, "warnings": warnings, "blockers": blockers, "facts": facts}

    facts["volume_ready"] = volume.status == "READY"
    meta = volume.spatial_meta or {}
    spacing = meta.get("spacing_mm")
    if isinstance(spacing, list) and len(spacing) == 3:
        sp = [float(x) for x in spacing if _to_float(x) is not None and float(x) > 0]
        if len(sp) == 3:
            ratio = max(sp) / min(sp)
            facts["anisotropy_ratio"] = ratio
            highlights.append(
                f"绑定影像 {volume.code}（{volume.source_format}），体素间距 {sp[0]:.2f} × {sp[1]:.2f} × {sp[2]:.2f} mm（各向异性比 {ratio:.2f}）。"
            )
            if ratio > 3.0:
                warnings.append(
                    f"体素各向异性比偏高（{ratio:.2f} > 3.0）：建议在 DAG 中确认各向同性重采样参数，避免 Marching Cubes 表面出现层间阶梯。"
                )
        else:
            highlights.append(f"绑定影像 {volume.code}（{volume.source_format}），状态：{volume.status}。")
    else:
        highlights.append(f"绑定影像 {volume.code}（{volume.source_format}），状态：{volume.status}。")

    if volume.status != "READY":
        blockers.append(f"绑定影像当前状态为 {volume.status}，须处于 READY 状态方可发起或定稿重建交付。")

    if meta.get("thick_slice_warning"):
        facts["thick_slice_warning"] = True
        warnings.append("影像层厚预警（> 3 mm）：三维表面可能出现阶梯伪影，体积与轮廓核查须对照原始 CT 切片。")

    if meta.get("hu_valid") is False:
        facts["hu_valid"] = False
        blockers.append("HU 分布异常预警（疑似非标准 HU 刻度，例如 [0, 255]）：经典阈值算子不可直接套用，须核查源数据定标。")
    elif meta.get("hu_valid") is True:
        facts["hu_valid"] = True

    deid = volume.deid_report or {}
    if deid:
        facts["has_deid_report"] = True
        facts["deid_date_shift_days"] = deid.get("date_shift_days")
        facts["deid_skipped_series_count"] = len(deid.get("skipped_series") or [])
        for w in deid.get("warnings") or []:
            warnings.append(f"脱敏/入库提示：{w}")

    if primary_run is None:
        highlights.append("尚未关联主重建 Run，完成重建并绑定主 Run 后可自动校核水密性、面数与体积偏差。")
        return {"highlights": highlights, "warnings": warnings, "blockers": blockers, "facts": facts}

    facts["run_succeeded"] = primary_run.status == "SUCCEEDED"
    highlights.append(f"主重建 Run {str(primary_run.id)[:8]}，状态：{primary_run.status}。")
    if primary_run.status != "SUCCEEDED":
        blockers.append(f"主重建 Run 当前状态为 {primary_run.status}，尚未收敛至 SUCCEEDED。")

    if node_executions:
        hit_count = sum(1 for n in node_executions if n.cache_hit)
        facts["cache_hit_ratio"] = hit_count / len(node_executions)
        highlights.append(f"节点缓存命中：{hit_count}/{len(node_executions)}（重跑复现率 {facts['cache_hit_ratio'] * 100:.0f}%）。")

        for node in node_executions:
            m = node.metrics or {}
            if "mask_volume_cm3" in m and _to_float(m.get("mask_volume_cm3")) is not None:
                val = float(m["mask_volume_cm3"])
                facts["mask_volume_cm3"] = val
                highlights.append(f"节点 {node.node_id}：掩码物理体积 {val:.2f} cm³。")
            if "pre_decimation_volume_cm3" in m and _to_float(m.get("pre_decimation_volume_cm3")) is not None:
                val = float(m["pre_decimation_volume_cm3"])
                facts["pre_decimation_volume_cm3"] = val
                highlights.append(f"节点 {node.node_id}：抽稀前水密体积 {val:.2f} cm³。")
            if "surface_area_cm2" in m and _to_float(m.get("surface_area_cm2")) is not None:
                highlights.append(
                    f"节点 {node.node_id}：网格表面积 {float(m['surface_area_cm2']):.2f} cm²。"
                )
            face_val = _to_int(m.get("faces") if "faces" in m else m.get("face_count"))
            if face_val is not None:
                facts["face_count"] = face_val
                wt = m.get("is_watertight")
                if wt is not None:
                    facts["is_watertight"] = bool(wt)
                wt_label = "水密" if wt else ("非水密" if wt is False else "未检测")
                highlights.append(f"节点 {node.node_id}：网格面数 {face_val:,}（{wt_label}）。")

    if facts["mask_volume_cm3"] and facts["pre_decimation_volume_cm3"]:
        mask_v = facts["mask_volume_cm3"]
        mesh_v = facts["pre_decimation_volume_cm3"]
        if mask_v > 0:
            diff_pct = abs(mesh_v - mask_v) / mask_v * 100.0
            if diff_pct > 5.0:
                warnings.append(
                    f"掩码体积（{mask_v:.2f} cm³）与抽稀前网格体积（{mesh_v:.2f} cm³）偏差达 {diff_pct:.1f}% > 5%：请检查是否存在孔洞、碎块非流形接触或平滑过度收缩。"
                )

    return {"highlights": highlights, "warnings": warnings, "blockers": blockers, "facts": facts}


def _evaluate_recon_qc_precheck(
    record: ClinicalRecord,
    assessment: dict[str, Any],
    category_name: str | None,
    collected: dict[str, Any],
    legacy_note: str | None = None,
) -> tuple[str, str, str, list[str], list[str]]:
    goal_map = {
        "RESEARCH_BENCHMARK": "科研基准与定量分析",
        "PRINT_3D": "3D 打印切片交付",
        "TEACHING_MODEL": "医学教学三维模型",
        "PREOP_REFERENCE": "择期术前规划参考",
    }
    artifact_map = {
        "NONE": "无明显伪影",
        "METAL": "金属伪影",
        "MOTION": "呼吸/运动伪影",
        "LOW_CONTRAST": "低对比度 / 薄皮质断裂风险",
    }

    goal_code = str(assessment.get("reconstruction_goal") or "RESEARCH_BENCHMARK").upper()
    goal_label = goal_map.get(goal_code, record.clinical_purpose or "三维重建交付")
    focus_area = str(assessment.get("focus_area") or record.anatomy_region).strip()
    artifact_risk = str(assessment.get("artifact_risk") or "NONE").upper()
    expected_watertight = bool(assessment.get("expected_watertight", goal_code == "PRINT_3D"))
    target_max_faces = _to_int(assessment.get("target_max_faces")) or 300000

    facts = collected["facts"]
    warnings = list(collected["warnings"])
    blockers = list(collected["blockers"])
    if legacy_note:
        warnings.insert(0, legacy_note)

    actions: list[str] = [
        f"围绕目标区域「{focus_area}」在 NiiVue 中同步核查轴/冠/矢三视图与 SPACE=RAS 三维网格贴合度。",
        f"交付目标「{goal_label}」完成后，建议导出离线 HTML 报告归档冻结参数快照与 SHA-256 指纹。",
    ]

    if artifact_risk in ("METAL", "MOTION", "LOW_CONTRAST"):
        risk_desc = artifact_map.get(artifact_risk, artifact_risk)
        warnings.append(f"登记存在「{risk_desc}」：经典 HU 阈值分割易产生毛刺、粘连或孔洞，请人工复核掩码边界。")
        if artifact_risk == "LOW_CONTRAST":
            actions.append("建议在重建工坊适当调整阈值区间并对比不同 morph_lcc 参数下的体积变化。")
        elif artifact_risk == "METAL":
            actions.append("金属高密度伪影易拉高局部 HU，请在导出前核查孤立高亮碎块是否已通过连通域剔除。")
        else:
            actions.append("运动伪影区域易出现重影阶梯，建议优先使用平滑节点或对照原切片标注缺陷坐标。")

    if expected_watertight or goal_code == "PRINT_3D":
        if facts["is_watertight"] is False:
            blockers.append(
                "当前主网格为非水密（non-watertight），不满足 3D 打印切片或封闭体积精确计量的交付要求。"
            )
            actions.append("建议先通过形态学清洗/连通域过滤减少碎块后重跑，或在下游切片软件中执行破面修复。")
        elif facts["is_watertight"] is None and facts["has_run"]:
            warnings.append("未能读取网格水密性指标，请在运行详情页或导出 STL 后人工确认网格封闭性。")

    if facts["face_count"] is not None and facts["face_count"] > target_max_faces:
        warnings.append(
            f"当前网格面数（{facts['face_count']:,}）超出设定上限（{target_max_faces:,}），网页阅片或传输可能卡顿。"
        )
        actions.append(f"建议在 mesh.decimate_and_export 节点将目标面数调低至 ≤ {target_max_faces:,} 后利用前序缓存快速重跑。")

    if not facts["has_volume"] or not facts["has_run"]:
        actions.insert(0, "先在上方绑定已就绪（READY）影像病例及 SUCCEEDED 主重建 Run，以获得完整自动指标校核。")

    if record.priority == "URGENT":
        warnings.append("该委托单标记为加急，请优先完成重建与质控核验。")

    combined_risks = blockers + warnings
    if blockers:
        grade = "BLOCK"
        label = "BLOCK · 存在阻断性质量问题"
        summary = (
            f"「{category_name or record.anatomy_region}」（{goal_label}）存在 {len(blockers)} 项阻断性预警，"
            "暂不建议直接签收定稿，请先按检查清单排查数据或调整重建参数。"
        )
    elif warnings or not facts["has_volume"] or not facts["has_run"]:
        grade = "WARN"
        label = "WARN · 需人工复核后交付"
        summary = (
            f"「{category_name or record.anatomy_region}」（{goal_label}）无阻断故障，但存在 {len(warnings)} 项质量/条件提示"
            "（或尚未绑定完整运行结果），建议逐项复核后再归档交付。"
        )
    else:
        grade = "PASS"
        label = "PASS · 质控指标就绪可交付"
        summary = (
            f"「{category_name or record.anatomy_region}」（{goal_label}）核心空间定标、运行状态与网格指标均满足设定约束，"
            "可进入人工抽检与报告归档流程。"
        )

    return grade, label, summary, actions, combined_risks


def _evaluate_benchmark_protocol(
    record: ClinicalRecord,
    assessment: dict[str, Any],
    category_name: str | None,
    collected: dict[str, Any],
    *,
    evaluation_count: int,
) -> tuple[str, str, str, list[str], list[str]]:
    source_map = {
        "PUBLIC_OPEN": "公开基准数据集",
        "DEID_INTERNAL": "脱敏内部课题数据",
        "SYNTHETIC": "合成黄金体模",
    }
    dataset_source = str(assessment.get("dataset_source") or "PUBLIC_OPEN").upper()
    source_label = source_map.get(dataset_source, dataset_source)
    has_gt = bool(assessment.get("has_ground_truth", False))
    require_deid = bool(assessment.get("require_deid_audit", dataset_source == "DEID_INTERNAL"))
    repro_note = str(assessment.get("reproducibility_note") or "").strip()

    facts = collected["facts"]
    warnings = list(collected["warnings"])
    blockers = list(collected["blockers"])
    actions: list[str] = [
        f"数据来源登记为「{source_label}」；保存离线报告即可冻结算子版本、参数 JSON 与输入 SHA-256。",
    ]

    if require_deid:
        if dataset_source == "DEID_INTERNAL" and not facts["has_deid_report"]:
            blockers.append("要求脱敏审计但未检测到关联影像的 deid_report，暂不满足课题数据合规共享要求。")
        elif facts["has_deid_report"]:
            if facts["deid_date_shift_days"] is not None:
                collected["highlights"].append(
                    f"DICOM 脱敏日期负向偏移：{facts['deid_date_shift_days']} 天；忽略辅助序列 {facts['deid_skipped_series_count']} 个。"
                )
            actions.append("请核验脱敏报告无明文 PHI 后再导出 dicom_deid.zip 或分享产物。")

    if has_gt:
        if evaluation_count <= 0:
            warnings.append("已声明具备专家 GT 掩码，但当前主 Run 尚未关联任何 3D 量化对比评测（Evaluations）。")
            actions.append("请前往「量化对比」页面计算 3D Dice、IoU 与体积差，客观评估当前阈值参数精度。")
        else:
            collected["highlights"].append(f"已关联 {evaluation_count} 条 3D 量化对比评测记录。")
    else:
        actions.append("当前无 GT 标准掩码，建议保留 3D Slicer / NiiVue 十字线多视角截图作为空间一致性核验依据。")

    if repro_note:
        collected["highlights"].append(f"复现基线说明：{repro_note}")

    if facts["cache_hit_ratio"] is not None and facts["cache_hit_ratio"] > 0:
        actions.append("节点缓存已生效：若需开展单变量消融（如仅改平滑迭代数），建议复用重跑链路保留 parent_run_id 溯源。")

    combined_risks = blockers + warnings
    if blockers:
        grade = "INCOMPLETE"
        label = "INCOMPLETE · 关键基准条件缺失"
        summary = f"「{category_name or record.anatomy_region}」科研复现预检发现 {len(blockers)} 项阻断缺失项，暂不可归档为标准基准。"
    elif warnings or not facts["has_volume"] or not facts["has_run"]:
        grade = "PARTIAL"
        label = "PARTIAL · 部分验证项待补全"
        summary = f"「{category_name or record.anatomy_region}」基础条件已就绪，但仍有 {len(warnings)} 项验证或对比评测待完成。"
    else:
        grade = "READY"
        label = "READY · 满足科研可复现归档标准"
        summary = f"「{category_name or record.anatomy_region}」的坐标定标、运行快照、合规脱敏与对比记录均已齐备。"

    return grade, label, summary, actions, combined_risks


def build_rule_reference_plan(
    record: ClinicalRecord,
    *,
    category: ClinicalCategory | None = None,
    volume: Volume | None = None,
    primary_run: PipelineRun | None = None,
    node_executions: list[NodeExecution] | None = None,
    evaluation_count: int = 0,
    scale_type_override: str | None = None,
) -> dict[str, Any]:
    """Generate deterministic reconstruction QC & reproducibility precheck payload."""
    assessment = record.clinical_assessment or {}
    requested_scale = scale_type_override or str(assessment.get("scale_type") or "recon_qc_precheck")
    legacy_note: str | None = None
    if requested_scale in _LEGACY_SCALE_ALIASES:
        legacy_note = (
            f"检测到旧版评估模板记录（{requested_scale}），已自动切换为定位 A「三维重建质控预检」规则重算；"
            "本平台不提供急诊分诊或临床诊疗决策。"
        )
        scale_type = "recon_qc_precheck"
    elif requested_scale not in ("recon_qc_precheck", "benchmark_protocol"):
        scale_type = "recon_qc_precheck"
    else:
        scale_type = requested_scale

    collected = _collect_imaging_and_metrics(volume, primary_run, node_executions)
    category_name = category.name if category else None

    if scale_type == "benchmark_protocol":
        grade, label, summary, actions, risk_flags = _evaluate_benchmark_protocol(
            record,
            assessment,
            category_name,
            collected,
            evaluation_count=evaluation_count,
        )
    else:
        grade, label, summary, actions, risk_flags = _evaluate_recon_qc_precheck(
            record,
            assessment,
            category_name,
            collected,
            legacy_note=legacy_note,
        )

    return {
        "channel": "rule",
        "generated_at": datetime.now(UTC).isoformat(),
        "scale_type": scale_type,
        "rule_plan": {
            "severity_grade": grade,
            "grade_label": label,
            "summary": summary,
            "imaging_highlights": collected["highlights"],
            "action_items": actions,
            "risk_flags": risk_flags,
        },
        "llm_plan": None,
        "llm_status": "DISABLED",
        "disclaimer": MANDATORY_DISCLAIMER,
    }
