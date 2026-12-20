"""Surface reconstruction operator wrapping core.geometry.mask_to_mesh_ras."""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, Field

from medrecon_engine.core.geometry import MAX_MESH_FACES, mask_to_mesh_ras
from medrecon_engine.core.io import export_stl_ras, load_mask_uint8
from medrecon_engine.core.types import ArtifactType, BaseOperator, ExecutionContext


class MarchingCubesParams(BaseModel):
    max_faces: int = Field(
        default=MAX_MESH_FACES,
        ge=1000,
        le=10_000_000,
        title="重建面数安全上限",
        description="超过该三角面数时抛出 MESH_TOO_DENSE 防止后续平滑/抽稀耗尽内存",
    )


class MarchingCubesOperator(BaseOperator):
    operator_id = "reconstruct.marching_cubes"
    version = "1.0.0"
    display_name = "Marching Cubes 表面重建"
    category = "reconstruct"
    description = "补边闭合 → 无 spacing Marching Cubes → 减 1 左乘 affine → 负行列式翻转 → SPACE=RAS 二进制 STL"
    input_spec = {"mask": ArtifactType.MASK_LABEL}
    output_spec = {"mesh": ArtifactType.MESH_STL}
    params_schema = MarchingCubesParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = MarchingCubesParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.15, "正在读取掩码")
        mask, affine = load_mask_uint8(inputs["mask"])
        ctx.check_cancelled()
        ctx.report_progress(0.4, "正在执行 Marching Cubes 等值面提取")
        mesh = mask_to_mesh_ras(mask, affine, max_faces=p.max_faces)
        ctx.check_cancelled()
        out_path = ctx.work_dir / "mesh.stl"
        export_stl_ras(mesh, out_path)
        ctx.report_progress(1.0, f"表面重建完成（{len(mesh.faces):,} 面）")
        return {"mesh": out_path}
