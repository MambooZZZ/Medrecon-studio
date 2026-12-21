"""Deterministic offline clinical rule engine (<50 ms, zero external dependencies).

Output schema reserves `llm_plan` and `llm_status` for Phase 5a dual-channel LLM integration.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from app.models.clinical import ClinicalCategory, ClinicalRecord
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.volume import Volume

MANDATORY_DISCLAIMER = (
    "本三维模型、几何指标及规则参考建议仅用于院内术前规划辅助、教学与科研质控，"
    "不构成医疗器械诊断或最终治疗决策，请由具备资质的临床医师结合原始影像综合判读。"
)


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _evaluate_trauma_triage(assessment: dict[str, Any]) -> tuple[str, str, str, list[str], list[str]]:
    fatal_injuries = assessment.get("fatal_injuries") or []
    if isinstance(fatal_injuries, list) and len(fatal_injuries) > 0:
        return (
            "I",
            "Ⅰ级 · 濒危/即刻致命伤（单项否决）",
            f"检测到 {len(fatal_injuries)} 项即刻危及生命指征，已触发创伤急救单项否决机制，建议立即进入抢救绿色通道。",
            [
                "即刻启动多学科创伤抢救团队（气道/呼吸/循环 ABCDE 评估）。",
                "优先保障生命体征稳定，必要时床旁超声/快速影像复核，延后非紧急三维重建。",
                "将加急三维重建仅用于明确危急解剖关系与急诊干预规划。",
            ],
            [f"即刻致命伤单项否决：{', '.join(str(x) for x in fatal_injuries)}"],
        )

    avpu = str(assessment.get("avpu") or "A").upper()
    sbp = _to_float(assessment.get("sbp_mmhg"))
    hr = _to_float(assessment.get("hr_bpm"))
    rr = _to_float(assessment.get("rr_bpm"))

    risk_flags: list[str] = []
    score = 0
    if avpu == "U":
        score += 4
        risk_flags.append("意识状态 U（无反应）")
    elif avpu == "P":
        score += 3
        risk_flags.append("意识状态 P（仅疼痛刺激有反应）")
    elif avpu == "V":
        score += 2
        risk_flags.append("意识状态 V（对声音有反应）")

    if sbp is not None:
        if sbp < 90:
            score += 3
            risk_flags.append(f"收缩压偏低（{sbp:.0f} mmHg < 90）")
        elif sbp < 100 or sbp > 180:
            score += 1
            risk_flags.append(f"收缩压异常波动（{sbp:.0f} mmHg）")

    if hr is not None:
        if hr > 120 or hr < 50:
            score += 2
            risk_flags.append(f"心率显著异常（{hr:.0f} bpm）")
        elif hr > 100 or hr < 60:
            score += 1
            risk_flags.append(f"心率轻度偏离（{hr:.0f} bpm）")

    if rr is not None:
        if rr > 29 or rr < 10:
            score += 3
            risk_flags.append(f"呼吸频率危急（{rr:.0f} 次/分）")
        elif rr > 24 or rr < 12:
            score += 1
            risk_flags.append(f"呼吸频率异常（{rr:.0f} 次/分）")

    if score >= 6:
        return (
            "I",
            "Ⅰ级 · 危重（急需复苏）",
            "综合 AVPU 与生命体征评分提示危重风险，建议按最高优先级实施监护与抢救评估。",
            [
                "立即建立双通路静脉补液并持续监测心电、血氧及血压。",
                "加急完成胸部/骨盆/脊柱关键 CT 复核并联动科室高级医师会诊。",
                "三维模型用于快速定位骨折移位与邻近大血管空间关系。",
            ],
            risk_flags,
        )
    if score >= 4:
        return (
            "II",
            "Ⅱ级 · 重症（高危优先）",
            "综合生命体征提示高危创伤状态，建议优先安排影像重建与专科会诊。",
            [
                "缩短候诊时间，密切动态复测生命体征（每 15 分钟一次）。",
                "优先执行标准创伤骨/胸廓重建 SOP，重点核验移位与隐匿损伤。",
                "提前通知相关手术科室评估急诊手术窗口。",
            ],
            risk_flags,
        )
    if score >= 2:
        return (
            "III",
            "Ⅲ级 · 紧急（限期处理）",
            "生命体征整体尚稳但存在预警指标，建议在规范时间内完成三维重建与术前评估。",
            [
                "安排常规优先队列进行三维重建，对照原始薄层 CT 核查边界。",
                "结合临床查体记录关注区域与疼痛部位，完善术前方案沟通。",
            ],
            risk_flags,
        )
    if score == 1:
        return (
            "IV",
            "Ⅳ级 · 次紧急（亚急诊）",
            "仅见单项轻度偏离指标，可按常规流程完成重建与科室质控。",
            [
                "按常规排程完成影像入库质检与标准重建流程。",
                "交付模型后由临床医师结合原始切片完成常规术前规划。",
            ],
            risk_flags,
        )
    return (
        "V",
        "Ⅴ级 · 非紧急（常规择期）",
        "当前评估生命体征平稳，无明显危急风险指标，建议按择期规划执行三维重建。",
        [
            "选用标准科室 SOP 模板执行三维重建并保留缓存以备后续微调。",
            "如需 3D 打印或教学存档，导出前核验 SPACE=RAS STL 水密性。",
        ],
        risk_flags,
    )


def _evaluate_thoracic_preop(
    record: ClinicalRecord,
    assessment: dict[str, Any],
    category_name: str | None,
) -> tuple[str, str, str, list[str], list[str]]:
    complexity = str(assessment.get("lesion_complexity") or "MODERATE").upper()
    bone_quality = str(assessment.get("bone_quality") or "NORMAL").upper()
    focus_area = str(assessment.get("focus_area") or record.anatomy_region).strip()
    surgical_goal = str(assessment.get("surgical_goal") or record.clinical_purpose).strip()

    risk_flags: list[str] = []
    actions: list[str] = [
        f"围绕关注区域「{focus_area}」开展 2D 轴位/冠矢状位与 3D 网格同坐标核验。",
        f"结合临床目的「{surgical_goal}」优先核查关键解剖界标与邻近重要结构距离。",
    ]

    if bone_quality in ("OSTEOPENIA", "OSTEOPOROSIS"):
        risk_flags.append(
            "骨质偏弱/骨质疏松提示：常规 HU 阈值可能出现薄皮质断裂或表面孔洞，建议适当下调阈值并检查连通域。"
        )
        actions.append("若骨皮质偏薄，建议技师在重建工坊适当调整阈值并对比抽稀前后体积变化。")

    if record.priority == "URGENT":
        risk_flags.append("该申请单已标记加急，请优先保障重建与质控审阅时效。")

    if complexity == "HIGH":
        grade = "HIGH"
        label = "高复杂度 · 重点术前规划"
        summary = f"「{category_name or record.anatomy_region}」病灶/解剖结构复杂度较高，建议执行高保真多视角核验与多学科讨论。"
        actions.append("建议保存轴位/冠状位/三维全览多张截图，并执行双版本参数对比（Evaluations）。")
    elif complexity == "LOW":
        grade = "LOW"
        label = "常规复杂度 · 标准规划"
        summary = f"「{category_name or record.anatomy_region}」结构清晰，适用科室标准 SOP 快速重建。"
        actions.append("确认掩码无检查床残留后可直接生成离线 HTML 报告归档。")
    else:
        grade = "MODERATE"
        label = "中等复杂度 · 规范核验"
        summary = f"「{category_name or record.anatomy_region}」适用标准三维重建 SOP，需关注边界连续性与体积指标。"
        actions.append("导出 STL 前核查表面抽稀比例、水密性徽章与 RAS+ 世界坐标一致性。")

    return grade, label, summary, actions, risk_flags


def _collect_imaging_highlights(
    volume: Volume | None,
    primary_run: PipelineRun | None,
    node_executions: list[NodeExecution] | None,
) -> tuple[list[str], list[str]]:
    highlights: list[str] = []
    warnings: list[str] = []

    if volume is None:
        highlights.append("尚未绑定影像病例，建议入库并绑定 READY 病例后重新生成建议。")
        return highlights, warnings

    meta = volume.spatial_meta or {}
    spacing = meta.get("spacing_mm")
    if isinstance(spacing, list) and len(spacing) == 3:
        highlights.append(
            f"绑定影像 {volume.code}（{volume.source_format}），体素间距 {spacing[0]:.2f} × {spacing[1]:.2f} × {spacing[2]:.2f} mm。"
        )
    else:
        highlights.append(f"绑定影像 {volume.code}（{volume.source_format}），状态：{volume.status}。")

    if meta.get("thick_slice_warning"):
        warnings.append("影像层厚预警（> 3 mm）：三维表面可能出现阶梯伪影，术前测量须对照原始 CT 切片。")
    if meta.get("hu_valid") is False:
        warnings.append("HU 分布异常预警（疑似非标准 HU 刻度 [0, 255]）：阈值分割参数需人工复核。")

    if primary_run is None:
        highlights.append("尚未关联主重建运行记录，请在完成三维重建后绑定主 Run 以纳入几何指标。")
        return highlights, warnings

    highlights.append(f"主重建 Run {str(primary_run.id)[:8]}，状态：{primary_run.status}。")
    if node_executions:
        for node in node_executions:
            m = node.metrics or {}
            if "mask_volume_cm3" in m:
                highlights.append(f"节点 {node.node_id}：掩码物理体积 {float(m['mask_volume_cm3']):.2f} cm³。")
            if "pre_decimation_volume_cm3" in m:
                highlights.append(
                    f"节点 {node.node_id}：抽稀前水密体积 {float(m['pre_decimation_volume_cm3']):.2f} cm³。"
                )
            if "surface_area_cm2" in m:
                highlights.append(
                    f"节点 {node.node_id}：网格表面积 {float(m['surface_area_cm2']):.2f} cm²。"
                )
            if "faces" in m:
                wt_label = "水密" if m.get("is_watertight") else "非水密"
                highlights.append(f"节点 {node.node_id}：网格面数 {int(m['faces']):,}（{wt_label}）。")
                if not m.get("is_watertight", True):
                    warnings.append(
                        f"网格 {node.node_id} 非完全水密，如需 3D 打印切片请先进行修复检查。"
                    )

    return highlights, warnings


def build_rule_reference_plan(
    record: ClinicalRecord,
    *,
    category: ClinicalCategory | None = None,
    volume: Volume | None = None,
    primary_run: PipelineRun | None = None,
    node_executions: list[NodeExecution] | None = None,
    scale_type_override: str | None = None,
) -> dict[str, Any]:
    """Generate structured rule-engine reference plan payload compatible with Phase 5a dual-channel."""
    assessment = record.clinical_assessment or {}
    scale_type = scale_type_override or str(assessment.get("scale_type") or "thoracic_bone_preop")
    if scale_type not in ("thoracic_bone_preop", "trauma_triage"):
        scale_type = "thoracic_bone_preop"

    if scale_type == "trauma_triage":
        grade, label, summary, actions, risk_flags = _evaluate_trauma_triage(assessment)
    else:
        grade, label, summary, actions, risk_flags = _evaluate_thoracic_preop(
            record, assessment, category.name if category else None
        )

    img_highlights, img_warnings = _collect_imaging_highlights(volume, primary_run, node_executions)
    combined_risks = risk_flags + img_warnings

    return {
        "channel": "rule",
        "generated_at": datetime.now(UTC).isoformat(),
        "scale_type": scale_type,
        "rule_plan": {
            "severity_grade": grade,
            "grade_label": label,
            "summary": summary,
            "imaging_highlights": img_highlights,
            "action_items": actions,
            "risk_flags": combined_risks,
        },
        "llm_plan": None,
        "llm_status": "DISABLED",
        "disclaimer": MANDATORY_DISCLAIMER,
    }
