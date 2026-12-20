"""Built-in branching & converging CT reconstruction preset DAGs (blueprint v2.5 §4.3)."""

from __future__ import annotations

import copy
from typing import Any

PRESET_TEMPLATES: list[dict[str, Any]] = [
    {
        "template_key": "ct_bone_recon",
        "version": 1,
        "name": "CT 骨骼三维重建（标准预设）",
        "is_preset": True,
        "dag_definition": {
            "nodes": [
                {"id": "input_raw", "type": "volume_source", "position": {"x": 0, "y": 180}},
                {
                    "id": "denoise_1",
                    "type": "operator",
                    "operator_id": "preprocess.denoise",
                    "params": {"method": "median", "radius": 1},
                    "position": {"x": 240, "y": 180},
                },
                {
                    "id": "bone_thresh",
                    "type": "operator",
                    "operator_id": "segment.threshold_hu",
                    "params": {"mode": "manual", "lower_hu": 300.0, "upper_hu": None},
                    "position": {"x": 500, "y": 80},
                },
                {
                    "id": "body_thresh",
                    "type": "operator",
                    "operator_id": "segment.threshold_hu",
                    "params": {"mode": "manual", "lower_hu": -500.0, "upper_hu": None},
                    "position": {"x": 500, "y": 280},
                },
                {
                    "id": "body_clean",
                    "type": "operator",
                    "operator_id": "segment.morph_lcc",
                    "params": {
                        "remove_border_axes": "none",
                        "min_volume_mm3": 0.0,
                        "top_k": 1,
                        "closing_radius": 2,
                        "fill_holes_2d": True,
                    },
                    "position": {"x": 760, "y": 280},
                },
                {
                    "id": "bone_in_body",
                    "type": "operator",
                    "operator_id": "segment.mask_logic",
                    "params": {"operation": "AND"},
                    "position": {"x": 1020, "y": 180},
                },
                {
                    "id": "bone_clean",
                    "type": "operator",
                    "operator_id": "segment.morph_lcc",
                    "params": {
                        "remove_border_axes": "none",
                        "min_volume_mm3": 500.0,
                        "top_k": None,
                        "closing_radius": 1,
                        "fill_holes_2d": False,
                    },
                    "position": {"x": 1280, "y": 180},
                },
                {
                    "id": "mc_1",
                    "type": "operator",
                    "operator_id": "reconstruct.marching_cubes",
                    "params": {"max_faces": 5000000},
                    "position": {"x": 1540, "y": 180},
                },
                {
                    "id": "smooth_1",
                    "type": "operator",
                    "operator_id": "mesh.smooth",
                    "params": {"iterations": 10, "lamb": 0.5, "nu": -0.53},
                    "position": {"x": 1800, "y": 180},
                },
                {
                    "id": "export_1",
                    "type": "operator",
                    "operator_id": "mesh.decimate_and_export",
                    "params": {"max_faces": 300000, "target_reduction": None},
                    "position": {"x": 2060, "y": 180},
                },
            ],
            "edges": [
                {"source_node": "input_raw", "source_port": "volume", "target_node": "denoise_1", "target_port": "volume"},
                {"source_node": "denoise_1", "source_port": "volume", "target_node": "bone_thresh", "target_port": "volume"},
                {"source_node": "denoise_1", "source_port": "volume", "target_node": "body_thresh", "target_port": "volume"},
                {"source_node": "body_thresh", "source_port": "mask", "target_node": "body_clean", "target_port": "mask"},
                {"source_node": "bone_thresh", "source_port": "mask", "target_node": "bone_in_body", "target_port": "mask_a"},
                {"source_node": "body_clean", "source_port": "mask", "target_node": "bone_in_body", "target_port": "mask_b"},
                {"source_node": "bone_in_body", "source_port": "mask", "target_node": "bone_clean", "target_port": "mask"},
                {"source_node": "bone_clean", "source_port": "mask", "target_node": "mc_1", "target_port": "mask"},
                {"source_node": "mc_1", "source_port": "mesh", "target_node": "smooth_1", "target_port": "mesh"},
                {"source_node": "smooth_1", "source_port": "mesh", "target_node": "export_1", "target_port": "mesh"},
            ],
        },
    },
    {
        "template_key": "ct_lung_recon",
        "version": 1,
        "name": "CT 肺部三维重建（标准预设）",
        "is_preset": True,
        "dag_definition": {
            "nodes": [
                {"id": "input_raw", "type": "volume_source", "position": {"x": 0, "y": 180}},
                {
                    "id": "air_thresh",
                    "type": "operator",
                    "operator_id": "segment.threshold_hu",
                    "params": {"mode": "manual", "lower_hu": -1050.0, "upper_hu": -400.0},
                    "position": {"x": 280, "y": 80},
                },
                {
                    "id": "body_thresh",
                    "type": "operator",
                    "operator_id": "segment.threshold_hu",
                    "params": {"mode": "manual", "lower_hu": -500.0, "upper_hu": None},
                    "position": {"x": 280, "y": 280},
                },
                {
                    "id": "body_clean",
                    "type": "operator",
                    "operator_id": "segment.morph_lcc",
                    "params": {
                        "remove_border_axes": "none",
                        "min_volume_mm3": 0.0,
                        "top_k": 1,
                        "closing_radius": 2,
                        "fill_holes_2d": True,
                    },
                    "position": {"x": 560, "y": 280},
                },
                {
                    "id": "lung_in_body",
                    "type": "operator",
                    "operator_id": "segment.mask_logic",
                    "params": {"operation": "AND"},
                    "position": {"x": 840, "y": 180},
                },
                {
                    "id": "lung_clean",
                    "type": "operator",
                    "operator_id": "segment.morph_lcc",
                    "params": {
                        "remove_border_axes": "xy",
                        "min_volume_mm3": 5000.0,
                        "top_k": 2,
                        "closing_radius": 2,
                        "fill_holes_2d": True,
                    },
                    "position": {"x": 1120, "y": 180},
                },
                {
                    "id": "mc_1",
                    "type": "operator",
                    "operator_id": "reconstruct.marching_cubes",
                    "params": {"max_faces": 5000000},
                    "position": {"x": 1400, "y": 180},
                },
                {
                    "id": "smooth_1",
                    "type": "operator",
                    "operator_id": "mesh.smooth",
                    "params": {"iterations": 10, "lamb": 0.5, "nu": -0.53},
                    "position": {"x": 1660, "y": 180},
                },
                {
                    "id": "export_1",
                    "type": "operator",
                    "operator_id": "mesh.decimate_and_export",
                    "params": {"max_faces": 300000, "target_reduction": None},
                    "position": {"x": 1920, "y": 180},
                },
            ],
            "edges": [
                {"source_node": "input_raw", "source_port": "volume", "target_node": "air_thresh", "target_port": "volume"},
                {"source_node": "input_raw", "source_port": "volume", "target_node": "body_thresh", "target_port": "volume"},
                {"source_node": "body_thresh", "source_port": "mask", "target_node": "body_clean", "target_port": "mask"},
                {"source_node": "air_thresh", "source_port": "mask", "target_node": "lung_in_body", "target_port": "mask_a"},
                {"source_node": "body_clean", "source_port": "mask", "target_node": "lung_in_body", "target_port": "mask_b"},
                {"source_node": "lung_in_body", "source_port": "mask", "target_node": "lung_clean", "target_port": "mask"},
                {"source_node": "lung_clean", "source_port": "mask", "target_node": "mc_1", "target_port": "mask"},
                {"source_node": "mc_1", "source_port": "mesh", "target_node": "smooth_1", "target_port": "mesh"},
                {"source_node": "smooth_1", "source_port": "mesh", "target_node": "export_1", "target_port": "mesh"},
            ],
        },
    },
]


def get_preset_dag(template_key: str) -> dict[str, Any]:
    for preset in PRESET_TEMPLATES:
        if preset["template_key"] == template_key:
            return copy.deepcopy(preset["dag_definition"])
    raise KeyError(f"Unknown preset template_key: {template_key}")
