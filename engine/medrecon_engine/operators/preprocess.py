"""Pure-Python preprocessing operators (nibabel + scipy only; NO SimpleITK)."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import nibabel as nib
import nibabel.processing as nib_proc
import numpy as np
from pydantic import BaseModel, Field, model_validator
from scipy import ndimage

from medrecon_engine.core.exceptions import VolumeTooLargeError
from medrecon_engine.core.io import load_nifti_float32, save_nifti_deterministic
from medrecon_engine.core.types import ArtifactType, BaseOperator, ExecutionContext

MAX_RESAMPLE_VOXELS = 250_000_000


class HuClipParams(BaseModel):
    min_hu: float = Field(
        default=-1024.0,
        title="HU 下限 (HU)",
        description="低于该阈值的体素截断至 min_hu（单位：HU），不进行灰阶归一化",
    )
    max_hu: float = Field(
        default=3071.0,
        title="HU 上限 (HU)",
        description="高于该阈值的体素截断至 max_hu（单位：HU），不进行灰阶归一化",
    )

    @model_validator(mode="after")
    def _check_range(self) -> "HuClipParams":
        if self.min_hu >= self.max_hu:
            raise ValueError("min_hu 必须小于 max_hu")
        return self


class HuClipOperator(BaseOperator):
    operator_id = "preprocess.hu_clip"
    version = "1.0.0"
    display_name = "HU 范围截断"
    category = "preprocess"
    description = "将 CT 体素截断至 [min_hu, max_hu] 闭区间，保留真实物理 HU 刻度不归一化"
    input_spec = {"volume": ArtifactType.CT_VOLUME_HU}
    output_spec = {"volume": ArtifactType.CT_VOLUME_HU}
    params_schema = HuClipParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = HuClipParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.1, "正在读取体数据")
        data, affine = load_nifti_float32(inputs["volume"])
        clipped = np.clip(data, p.min_hu, p.max_hu)
        ctx.check_cancelled()
        out_path = ctx.work_dir / "volume.nii.gz"
        save_nifti_deterministic(clipped, affine, out_path, dtype=np.int16)
        ctx.report_progress(1.0, "HU 截断完成")
        return {"volume": out_path}


class DenoiseParams(BaseModel):
    method: Literal["median", "gaussian"] = Field(
        default="median",
        title="滤波方法",
        description="median（中值滤波，保边缘）或 gaussian（各向异性物理毫米高斯平滑）",
    )
    radius: int = Field(
        default=1,
        ge=1,
        le=3,
        title="中值滤波半径 (体素)",
        description="仅 method=median 生效，核边长为 2 * radius + 1",
    )
    sigma_mm: float = Field(
        default=1.0,
        gt=0.0,
        le=5.0,
        title="高斯标准差 (mm)",
        description="仅 method=gaussian 生效，按各轴物理间距换算为体素 sigma",
    )


class DenoiseOperator(BaseOperator):
    operator_id = "preprocess.denoise"
    version = "1.0.0"
    display_name = "三维去噪滤波"
    category = "preprocess"
    description = "使用 scipy.ndimage 执行中值滤波或按物理毫米换算的高斯滤波，保持仿射矩阵不变"
    input_spec = {"volume": ArtifactType.CT_VOLUME_HU}
    output_spec = {"volume": ArtifactType.CT_VOLUME_HU}
    params_schema = DenoiseParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = DenoiseParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.1, "正在读取体数据")
        data, affine = load_nifti_float32(inputs["volume"])
        ctx.check_cancelled()
        if p.method == "median":
            size = 2 * p.radius + 1
            ctx.report_progress(0.3, f"执行 3D 中值滤波 (核 {size}³)")
            filtered = ndimage.median_filter(data, size=size)
        else:
            spacing_mm = nib.affines.voxel_sizes(affine)
            sigmas = tuple(float(p.sigma_mm) / max(float(s), 1e-6) for s in spacing_mm)
            ctx.report_progress(0.3, f"执行物理高斯滤波 (sigma_mm={p.sigma_mm})")
            filtered = ndimage.gaussian_filter(data, sigma=sigmas)
        ctx.check_cancelled()
        out_path = ctx.work_dir / "volume.nii.gz"
        save_nifti_deterministic(filtered, affine, out_path, dtype=np.int16)
        ctx.report_progress(1.0, "滤波完成")
        return {"volume": out_path}


class IsotropicResampleParams(BaseModel):
    target_spacing_mm: float = Field(
        default=1.0,
        ge=0.5,
        le=5.0,
        title="目标各向同性间距 (mm)",
        description="强制限制 ≥ 0.5 mm，且预估输出体素总数 ≤ 2.5e8 防止内存溢出",
    )


class IsotropicResampleOperator(BaseOperator):
    operator_id = "preprocess.isotropic_resample"
    version = "1.0.0"
    display_name = "各向同性重采样"
    category = "preprocess"
    description = "基于 nibabel resample_from_to 线性插值重采样至统一毫米体素间距（空气填充 -1024 HU）"
    input_spec = {"volume": ArtifactType.CT_VOLUME_HU}
    output_spec = {"volume": ArtifactType.CT_VOLUME_HU}
    params_schema = IsotropicResampleParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = IsotropicResampleParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.1, "正在读取体数据几何信息")
        data, affine = load_nifti_float32(inputs["volume"])

        old_shape = np.asarray(data.shape, dtype=np.float64)
        old_spacing = np.asarray(nib.affines.voxel_sizes(affine), dtype=np.float64)
        target_sp = float(p.target_spacing_mm)

        # Preserve physical FOV and center while adjusting step size along each axis.
        scale = target_sp / old_spacing
        new_shape_arr = np.maximum(1, np.rint(old_shape / scale).astype(np.int64))
        total_voxels = int(new_shape_arr[0]) * int(new_shape_arr[1]) * int(new_shape_arr[2])
        if total_voxels > MAX_RESAMPLE_VOXELS:
            raise VolumeTooLargeError(
                message=(
                    f"目标间距 {target_sp:.2f} mm 将生成 {total_voxels:,} 个体素，"
                    f"超过安全上限 {MAX_RESAMPLE_VOXELS:,}，请增大 target_spacing_mm"
                ),
                detail={
                    "estimated_voxels": total_voxels,
                    "max_voxels": MAX_RESAMPLE_VOXELS,
                    "target_shape": [int(x) for x in new_shape_arr],
                },
            )

        exact_scale = old_shape / new_shape_arr.astype(np.float64)
        new_affine = np.eye(4, dtype=np.float64)
        new_affine[:3, :3] = affine[:3, :3] @ np.diag(exact_scale)
        new_affine[:3, 3] = affine[:3, 3] + 0.5 * (affine[:3, :3] @ (exact_scale - 1.0))
        new_shape = (int(new_shape_arr[0]), int(new_shape_arr[1]), int(new_shape_arr[2]))

        ctx.check_cancelled()
        ctx.report_progress(0.35, f"执行重采样 {data.shape} -> {new_shape}")
        src_img = nib.Nifti1Image(data, affine)
        resampled = nib_proc.resample_from_to(src_img, (new_shape, new_affine), order=1, cval=-1024)
        ctx.check_cancelled()

        out_path = ctx.work_dir / "volume.nii.gz"
        save_nifti_deterministic(np.asarray(resampled.dataobj), new_affine, out_path, dtype=np.int16)
        ctx.report_progress(1.0, "重采样完成")
        return {"volume": out_path}
