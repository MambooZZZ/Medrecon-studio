"""Pure-Python segmentation and morphology operators (nibabel + scipy/skimage only)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import nibabel as nib
import nibabel.processing as nib_proc
import numpy as np
from pydantic import BaseModel, Field, model_validator
from scipy import ndimage
from skimage.filters import threshold_otsu
from skimage.morphology import ball

from medrecon_engine.core.io import (
    load_mask_uint8,
    load_nifti_float32,
    save_nifti_deterministic,
)
from medrecon_engine.core.types import ArtifactType, BaseOperator, ExecutionContext


class ThresholdHuParams(BaseModel):
    mode: Literal["manual", "otsu"] = Field(
        default="manual",
        title="阈值模式",
        description="manual（指定 HU 区间）或 otsu（自适应全局阈值）",
    )
    lower_hu: float = Field(
        default=300.0,
        title="HU 下限 (HU)",
        description="仅 manual 生效；保留体素值 ≥ lower_hu 的区域",
    )
    upper_hu: float | None = Field(
        default=None,
        title="HU 上限 (HU)",
        description="可选；指定后取闭区间 [lower_hu, upper_hu]，留空表示不限上限",
    )

    @model_validator(mode="after")
    def _check_bounds(self) -> "ThresholdHuParams":
        if self.upper_hu is not None and self.lower_hu > self.upper_hu:
            raise ValueError("lower_hu 不能大于 upper_hu")
        return self


class ThresholdHuOperator(BaseOperator):
    operator_id = "segment.threshold_hu"
    version = "1.0.0"
    display_name = "HU 阈值分割"
    category = "segment"
    description = "按 HU 物理刻度闭区间或 Otsu 自适应阈值生成二值前景掩码 (uint8)"
    input_spec = {"volume": ArtifactType.CT_VOLUME_HU}
    output_spec = {"mask": ArtifactType.MASK_LABEL}
    params_schema = ThresholdHuParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = ThresholdHuParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.1, "正在读取体数据")
        data, affine = load_nifti_float32(inputs["volume"])

        if p.mode == "otsu":
            if float(np.max(data)) == float(np.min(data)):
                mask = np.zeros(data.shape, dtype=np.uint8)
            else:
                thresh = float(threshold_otsu(data))
                mask = (data >= thresh).astype(np.uint8)
        else:
            cond = data >= float(p.lower_hu)
            if p.upper_hu is not None:
                cond = cond & (data <= float(p.upper_hu))
            mask = cond.astype(np.uint8)

        ctx.check_cancelled()
        out_path = ctx.work_dir / "mask.nii.gz"
        save_nifti_deterministic(mask, affine, out_path, dtype=np.uint8)
        ctx.report_progress(1.0, "阈值分割完成")
        return {"mask": out_path}


class MaskLogicParams(BaseModel):
    operation: Literal["AND", "OR", "SUB"] = Field(
        default="AND",
        title="布尔运算类型",
        description="AND（交集）、OR（并集）或 SUB（mask_a 减去 mask_b）",
    )


class MaskLogicOperator(BaseOperator):
    operator_id = "segment.mask_logic"
    version = "1.0.0"
    display_name = "掩码布尔运算"
    category = "segment"
    description = "对两个掩码执行 AND / OR / SUB；若网格不一致则最近邻重采样 mask_b 至 mask_a 网格"
    input_spec = {
        "mask_a": ArtifactType.MASK_LABEL,
        "mask_b": ArtifactType.MASK_LABEL,
    }
    output_spec = {"mask": ArtifactType.MASK_LABEL}
    params_schema = MaskLogicParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = MaskLogicParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.1, "正在读取双输入掩码")
        mask_a, aff_a = load_mask_uint8(inputs["mask_a"])
        mask_b, aff_b = load_mask_uint8(inputs["mask_b"])

        if mask_a.shape != mask_b.shape or not np.allclose(aff_a, aff_b, atol=1e-3):
            ctx.report_progress(0.35, "网格不一致，正在最近邻对齐 mask_b 至 mask_a")
            src_b = nib.Nifti1Image(mask_b, aff_b)
            aligned_b = nib_proc.resample_from_to(src_b, (mask_a.shape, aff_a), order=0, cval=0)
            mask_b = (np.asarray(aligned_b.dataobj) > 0).astype(np.uint8)

        bin_a = mask_a > 0
        bin_b = mask_b > 0
        if p.operation == "AND":
            result = bin_a & bin_b
        elif p.operation == "OR":
            result = bin_a | bin_b
        else:
            result = bin_a & (~bin_b)

        ctx.check_cancelled()
        out_path = ctx.work_dir / "mask.nii.gz"
        save_nifti_deterministic(result.astype(np.uint8), aff_a, out_path, dtype=np.uint8)
        ctx.report_progress(1.0, f"掩码 {p.operation} 完成")
        return {"mask": out_path}


class MorphLccParams(BaseModel):
    # Default MUST remain "none" per blueprint v2.5 & AGENTS.md §3 so body masks are preserved.
    remove_border_axes: Literal["none", "xy", "xyz"] = Field(
        default="none",
        title="去除触边连通域轴",
        description="none（默认不去除，适合体部掩码）、xy（仅去除触及前后左右四侧边界的体外空气，适合肺部）或 xyz（六面均去）",
    )
    min_volume_mm3: float = Field(
        default=0.0,
        ge=0.0,
        title="最小连通域体积 (mm³)",
        description="过滤小于该物理体积（mm³）的碎屑连通域；0 表示不按体积过滤",
    )
    top_k: int | None = Field(
        default=None,
        ge=1,
        le=100,
        title="保留最大连通域数量",
        description="按体素数从大到小仅保留前 K 个连通域（如肺部 2、体部 1）；留空表示全部保留",
    )
    closing_radius: int = Field(
        default=0,
        ge=0,
        le=5,
        title="3D 闭运算半径 (体素)",
        description="球形结构元闭运算半径，用于桥接微小断裂；0 表示跳过",
    )
    fill_holes_2d: bool = Field(
        default=False,
        title="轴位逐层 2D 填洞",
        description="在 RAS+ 轴位切片（第 2 轴 k）逐层填充内部空洞",
    )


def _touching_border_labels(labeled: np.ndarray, axes_mode: str) -> set[int]:
    border_labels: set[int] = set()
    if axes_mode in ("xy", "xyz"):
        border_labels.update(np.unique(labeled[0, :, :]).tolist())
        border_labels.update(np.unique(labeled[-1, :, :]).tolist())
        border_labels.update(np.unique(labeled[:, 0, :]).tolist())
        border_labels.update(np.unique(labeled[:, -1, :]).tolist())
    if axes_mode == "xyz":
        border_labels.update(np.unique(labeled[:, :, 0]).tolist())
        border_labels.update(np.unique(labeled[:, :, -1]).tolist())
    border_labels.discard(0)
    return border_labels


class MorphLccOperator(BaseOperator):
    operator_id = "segment.morph_lcc"
    version = "1.0.0"
    display_name = "连通域清洗与形态学后处理"
    category = "segment"
    description = "固定顺序：去触边连通域 → 最小物理体积过滤 → Top-K → 3D 闭运算 → 轴位 2D 填洞"
    input_spec = {"mask": ArtifactType.MASK_LABEL}
    output_spec = {"mask": ArtifactType.MASK_LABEL}
    params_schema = MorphLccParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = MorphLccParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.1, "正在读取掩码")
        raw_mask, affine = load_mask_uint8(inputs["mask"])
        binary = raw_mask > 0

        if not np.any(binary):
            out_path = ctx.work_dir / "mask.nii.gz"
            save_nifti_deterministic(np.zeros(binary.shape, dtype=np.uint8), affine, out_path, dtype=np.uint8)
            ctx.report_progress(1.0, "输入掩码为空，原样输出")
            return {"mask": out_path}

        # Step 1-3: connected components (remove border -> min_volume_mm3 -> top_k)
        need_components = (
            p.remove_border_axes != "none" or p.min_volume_mm3 > 0.0 or p.top_k is not None
        )
        if need_components:
            ctx.report_progress(0.25, "正在标记三维连通域")
            labeled, num_features = ndimage.label(binary)
            if num_features > 0:
                counts = np.bincount(labeled.ravel())
                keep_mask = np.ones(num_features + 1, dtype=bool)
                keep_mask[0] = False

                # Step 1: border removal
                if p.remove_border_axes != "none":
                    for lbl in _touching_border_labels(labeled, p.remove_border_axes):
                        keep_mask[lbl] = False

                # Step 2: physical volume filter (mm^3)
                if p.min_volume_mm3 > 0.0:
                    voxel_vol_mm3 = abs(float(np.linalg.det(affine[:3, :3])))
                    vols_mm3 = counts.astype(np.float64) * voxel_vol_mm3
                    keep_mask &= vols_mm3 >= float(p.min_volume_mm3)

                # Step 3: top_k largest surviving components
                if p.top_k is not None:
                    surviving = np.flatnonzero(keep_mask)
                    if len(surviving) > p.top_k:
                        order = surviving[np.argsort(counts[surviving])[::-1]]
                        new_keep = np.zeros(num_features + 1, dtype=bool)
                        new_keep[order[: p.top_k]] = True
                        keep_mask = new_keep

                binary = keep_mask[labeled]

        ctx.check_cancelled()

        # Step 4: 3D closing with spherical structuring element
        if p.closing_radius > 0 and np.any(binary):
            ctx.report_progress(0.55, f"执行 3D 闭运算 (radius={p.closing_radius})")
            struct = ball(p.closing_radius)
            binary = ndimage.binary_closing(binary, structure=struct)

        ctx.check_cancelled()

        # Step 5: axial 2D hole filling over axis 2 (k) in RAS+ (i, j, k) order
        if p.fill_holes_2d and np.any(binary):
            ctx.report_progress(0.75, "执行轴位逐层 2D 填洞")
            filled = np.empty_like(binary, dtype=bool)
            n_slices = binary.shape[2]
            for k in range(n_slices):
                if k % 25 == 0:
                    ctx.check_cancelled()
                filled[:, :, k] = ndimage.binary_fill_holes(binary[:, :, k])
            binary = filled

        out_path = ctx.work_dir / "mask.nii.gz"
        save_nifti_deterministic(binary.astype(np.uint8), affine, out_path, dtype=np.uint8)
        ctx.report_progress(1.0, "形态学清洗完成")
        return {"mask": out_path}
