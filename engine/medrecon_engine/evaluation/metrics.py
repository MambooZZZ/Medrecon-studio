"""Pure-Python 3D quantitative comparison metrics (nibabel + numpy + trimesh)."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import nibabel as nib
import numpy as np
import trimesh
from nibabel.processing import resample_from_to

from medrecon_engine.core.io import load_mask_uint8, to_uint8_mask


def _select_foreground(mask: np.ndarray, labels: Sequence[int] | None) -> np.ndarray:
    """Return boolean foreground mask; merges all labels > 0 when labels is None/empty."""
    if labels:
        label_vals = [int(v) for v in labels]
        return np.isin(mask, label_vals)
    return mask > 0


def _voxel_volume_mm3(affine: np.ndarray) -> float:
    return abs(float(np.linalg.det(affine[:3, :3])))


def compute_mask_bbox_ras(
    shape: tuple[int, int, int],
    affine: np.ndarray,
    mask: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray]:
    """Compute physical RAS+ axis-aligned bounding box (min_xyz, max_xyz) in mm."""
    if mask is not None and np.any(mask > 0):
        coords = np.argwhere(mask > 0)
        ijk_min = coords.min(axis=0)
        ijk_max = coords.max(axis=0)
    else:
        ijk_min = np.array([0, 0, 0], dtype=np.int64)
        ijk_max = np.array([max(0, s - 1) for s in shape], dtype=np.int64)

    corners = np.array(
        [
            [ijk_min[0], ijk_min[1], ijk_min[2]],
            [ijk_min[0], ijk_min[1], ijk_max[2]],
            [ijk_min[0], ijk_max[1], ijk_min[2]],
            [ijk_min[0], ijk_max[1], ijk_max[2]],
            [ijk_max[0], ijk_min[1], ijk_min[2]],
            [ijk_max[0], ijk_min[1], ijk_max[2]],
            [ijk_max[0], ijk_max[1], ijk_min[2]],
            [ijk_max[0], ijk_max[1], ijk_max[2]],
        ],
        dtype=np.float64,
    )
    world = nib.affines.apply_affine(affine, corners)
    return world.min(axis=0), world.max(axis=0)


def evaluate_masks(
    baseline_path: Path,
    candidate_path: Path,
    *,
    baseline_labels: Sequence[int] | None = None,
    candidate_labels: Sequence[int] | None = None,
) -> dict[str, Any]:
    """Compare two 3D label masks in RAS+ mm space (Dice, IoU, physical volumes).

    Native physical volumes are computed on each mask's own voxel grid before resampling.
    When shapes or affines differ, the candidate mask is resampled onto the baseline grid
    with nearest-neighbor interpolation (order=0, cval=0) per AGENTS.md §2.
    """
    base_raw, base_affine = load_mask_uint8(Path(baseline_path))
    cand_raw, cand_affine = load_mask_uint8(Path(candidate_path))

    base_fg = _select_foreground(base_raw, baseline_labels)
    cand_fg_native = _select_foreground(cand_raw, candidate_labels)

    base_voxels = int(np.count_nonzero(base_fg))
    cand_native_voxels = int(np.count_nonzero(cand_fg_native))

    base_vol_cm3 = base_voxels * _voxel_volume_mm3(base_affine) / 1000.0
    cand_vol_cm3 = cand_native_voxels * _voxel_volume_mm3(cand_affine) / 1000.0
    vol_diff_cm3 = cand_vol_cm3 - base_vol_cm3
    vol_rel_diff_pct: float | None = (
        round((vol_diff_cm3 / base_vol_cm3) * 100.0, 2) if base_vol_cm3 > 0.0 else None
    )

    resampled = False
    if cand_raw.shape != base_raw.shape or not np.allclose(cand_affine, base_affine, atol=1e-4):
        cand_bin_img = nib.Nifti1Image(cand_fg_native.astype(np.uint8), cand_affine)
        aligned_img = resample_from_to(
            cand_bin_img,
            (base_raw.shape, base_affine),
            order=0,
            cval=0,
        )
        cand_fg_aligned = to_uint8_mask(np.asarray(aligned_img.dataobj)) > 0
        resampled = True
    else:
        cand_fg_aligned = cand_fg_native

    cand_aligned_voxels = int(np.count_nonzero(cand_fg_aligned))
    inter_voxels = int(np.count_nonzero(base_fg & cand_fg_aligned))
    union_voxels = base_voxels + cand_aligned_voxels - inter_voxels

    if base_voxels == 0 and cand_aligned_voxels == 0:
        dice = 1.0
        iou = 1.0
    else:
        denom = base_voxels + cand_aligned_voxels
        dice = (2.0 * inter_voxels / denom) if denom > 0 else 0.0
        iou = (inter_voxels / union_voxels) if union_voxels > 0 else 0.0

    return {
        "comparison_type": "MASK_LABEL",
        "dice": round(float(dice), 6),
        "iou": round(float(iou), 6),
        "baseline_volume_cm3": round(float(base_vol_cm3), 4),
        "candidate_volume_cm3": round(float(cand_vol_cm3), 4),
        "volume_diff_cm3": round(float(vol_diff_cm3), 4),
        "volume_rel_diff_pct": vol_rel_diff_pct,
        "baseline_voxels": base_voxels,
        "candidate_voxels": cand_native_voxels,
        "intersection_voxels": inter_voxels,
        "resampled": resampled,
        "baseline_labels": [int(v) for v in baseline_labels] if baseline_labels else None,
        "candidate_labels": [int(v) for v in candidate_labels] if candidate_labels else None,
    }


def evaluate_meshes(baseline_path: Path, candidate_path: Path) -> dict[str, Any]:
    """Compare geometric metrics between two binary STL surface meshes."""
    base_mesh = trimesh.load(str(Path(baseline_path)), force="mesh")
    cand_mesh = trimesh.load(str(Path(candidate_path)), force="mesh")

    base_faces = int(len(base_mesh.faces))
    cand_faces = int(len(cand_mesh.faces))
    base_area_cm2 = float(base_mesh.area / 100.0)
    cand_area_cm2 = float(cand_mesh.area / 100.0)
    base_wt = bool(base_mesh.is_watertight)
    cand_wt = bool(cand_mesh.is_watertight)

    base_vol_cm3: float | None = float(base_mesh.volume / 1000.0) if base_wt else None
    cand_vol_cm3: float | None = float(cand_mesh.volume / 1000.0) if cand_wt else None
    vol_diff_cm3: float | None = (
        (cand_vol_cm3 - base_vol_cm3)
        if base_vol_cm3 is not None and cand_vol_cm3 is not None
        else None
    )

    return {
        "comparison_type": "MESH_STL",
        "baseline_face_count": base_faces,
        "candidate_face_count": cand_faces,
        "face_count_diff": cand_faces - base_faces,
        "baseline_surface_area_cm2": round(base_area_cm2, 4),
        "candidate_surface_area_cm2": round(cand_area_cm2, 4),
        "surface_area_diff_cm2": round(cand_area_cm2 - base_area_cm2, 4),
        "baseline_is_watertight": base_wt,
        "candidate_is_watertight": cand_wt,
        "baseline_volume_cm3": round(base_vol_cm3, 4) if base_vol_cm3 is not None else None,
        "candidate_volume_cm3": round(cand_vol_cm3, 4) if cand_vol_cm3 is not None else None,
        "volume_diff_cm3": round(vol_diff_cm3, 4) if vol_diff_cm3 is not None else None,
    }
