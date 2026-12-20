"""Shared artifact metadata calculation for MASK_LABEL, MESH_STL, and METRICS_JSON."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import trimesh

from medrecon_engine.core.io import load_mask_uint8
from medrecon_engine.core.types import ArtifactType


def compute_artifact_metrics(artifact_type: ArtifactType, path: Path) -> dict[str, Any]:
    """Compute standardized metadata dict for a persisted artifact file."""
    target = Path(path)
    if artifact_type == ArtifactType.MASK_LABEL:
        mask, affine = load_mask_uint8(target)
        fg_voxels = int(np.count_nonzero(mask))
        voxel_vol_mm3 = abs(float(np.linalg.det(affine[:3, :3])))
        volume_cm3 = fg_voxels * voxel_vol_mm3 / 1000.0
        labels = [int(v) for v in np.unique(mask) if v > 0]
        return {
            "shape": [int(x) for x in mask.shape],
            "foreground_voxels": fg_voxels,
            "mask_volume_cm3": round(volume_cm3, 4),
            "labels": labels,
        }

    if artifact_type == ArtifactType.MESH_STL:
        mesh = trimesh.load(str(target), force="mesh")
        is_watertight = bool(mesh.is_watertight)
        volume_cm3 = float(mesh.volume / 1000.0) if is_watertight else None
        return {
            "vertex_count": int(len(mesh.vertices)),
            "face_count": int(len(mesh.faces)),
            "is_watertight": is_watertight,
            "volume_cm3": round(volume_cm3, 4) if volume_cm3 is not None else None,
            "surface_area_cm2": round(float(mesh.area / 100.0), 4),
        }

    if artifact_type == ArtifactType.METRICS_JSON:
        data = json.loads(target.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {"value": data}

    return {}
