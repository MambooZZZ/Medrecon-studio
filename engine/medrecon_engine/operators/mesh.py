"""Mesh smoothing and safe decimation/export operators (trimesh + fast-simplification)."""

from __future__ import annotations

import json
from pathlib import Path

import trimesh
from pydantic import BaseModel, Field

from medrecon_engine.core.geometry import DEFAULT_TARGET_MAX_FACES, decimate_mesh_safe
from medrecon_engine.core.io import export_stl_ras
from medrecon_engine.core.types import ArtifactType, BaseOperator, ExecutionContext


def _clean_mesh(mesh: trimesh.Trimesh) -> trimesh.Trimesh:
    """Remove degenerate/duplicate faces and unreferenced vertices safely on trimesh 4/5."""
    mesh.update_faces(mesh.nondegenerate_faces())
    mesh.update_faces(mesh.unique_faces())
    mesh.remove_unreferenced_vertices()
    return mesh


class MeshSmoothParams(BaseModel):
    iterations: int = Field(
        default=10,
        ge=0,
        le=100,
        title="Taubin 平滑迭代次数",
        description="无收缩平滑迭代次数；0 表示跳过平滑仅清理退化面片",
    )
    lamb: float = Field(
        default=0.5,
        gt=0.0,
        lt=1.0,
        title="收缩系数 λ",
        description="Taubin 正向平滑因子（0 < λ < 1）",
    )
    nu: float = Field(
        default=-0.53,
        gt=-1.0,
        lt=0.0,
        title="膨胀补偿系数 μ",
        description="Taubin 反向防收缩因子（通常略大于 -λ，如 -0.53）",
    )


class MeshSmoothOperator(BaseOperator):
    operator_id = "mesh.smooth"
    version = "1.0.0"
    display_name = "Taubin 无收缩平滑"
    category = "mesh"
    description = "使用 trimesh Taubin 算法平滑三角网格并清理退化面片，导出 SPACE=RAS 二进制 STL"
    input_spec = {"mesh": ArtifactType.MESH_STL}
    output_spec = {"mesh": ArtifactType.MESH_STL}
    params_schema = MeshSmoothParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = MeshSmoothParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.15, "正在读取 STL 网格")
        mesh = trimesh.load(str(inputs["mesh"]), force="mesh")
        if p.iterations > 0 and len(mesh.faces) > 0:
            ctx.report_progress(0.45, f"执行 Taubin 平滑（{p.iterations} 次迭代）")
            trimesh.smoothing.filter_taubin(mesh, lamb=p.lamb, nu=p.nu, iterations=p.iterations)
        ctx.check_cancelled()
        mesh = _clean_mesh(mesh)
        out_path = ctx.work_dir / "mesh.stl"
        export_stl_ras(mesh, out_path)
        ctx.report_progress(1.0, "网格平滑完成")
        return {"mesh": out_path}


class MeshDecimateParams(BaseModel):
    max_faces: int = Field(
        default=DEFAULT_TARGET_MAX_FACES,
        ge=1000,
        le=5_000_000,
        title="最大输出三角面数",
        description="超出该上限时自动使用 fast-simplification 抽稀（默认 300,000 面以保证浏览器流畅渲染）",
    )
    target_reduction: float | None = Field(
        default=None,
        gt=0.0,
        lt=0.99,
        title="目标抽稀比例",
        description="可选，例如 0.5 表示削减约 50% 面数；与 max_faces 取较强约束",
    )


class MeshDecimateAndExportOperator(BaseOperator):
    operator_id = "mesh.decimate_and_export"
    version = "1.0.0"
    display_name = "安全抽稀与指标导出"
    category = "mesh"
    description = "先记录抽稀前水密体积，按需安全抽稀并导出 SPACE=RAS 二进制 STL 与 metrics.json"
    input_spec = {"mesh": ArtifactType.MESH_STL}
    output_spec = {
        "mesh": ArtifactType.MESH_STL,
        "metrics": ArtifactType.METRICS_JSON,
    }
    params_schema = MeshDecimateParams

    def run(
        self,
        inputs: dict[str, Path],
        params: BaseModel,
        ctx: ExecutionContext,
    ) -> dict[str, Path]:
        p = MeshDecimateParams.model_validate(params)
        ctx.check_cancelled()
        ctx.report_progress(0.15, "正在读取 STL 网格")
        mesh = trimesh.load(str(inputs["mesh"]), force="mesh")
        ctx.check_cancelled()
        ctx.report_progress(0.5, "计算抽稀前几何指标并按需抽稀")
        out_mesh, metrics = decimate_mesh_safe(
            mesh,
            max_faces=p.max_faces,
            target_reduction=p.target_reduction,
        )
        mesh_path = ctx.work_dir / "mesh.stl"
        export_stl_ras(out_mesh, mesh_path)

        metrics_path = ctx.work_dir / "metrics.json"
        metrics_path.write_text(
            json.dumps(metrics, ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        ctx.report_progress(1.0, f"导出完成（{metrics['face_count_after']:,} 面）")
        return {"mesh": mesh_path, "metrics": metrics_path}
