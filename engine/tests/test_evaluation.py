"""Unit tests for 3D mask Dice/IoU/volume evaluation and dual-mesh comparison."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from medrecon_engine.core.geometry import mask_to_mesh_ras
from medrecon_engine.core.io import export_stl_ras, save_nifti_deterministic
from medrecon_engine.evaluation import compute_mask_bbox_ras, evaluate_masks, evaluate_meshes
from tests.fixtures.synthetic import make_sphere_mask


def test_evaluate_masks_identical_shifted_and_multilabel(tmp_path: Path) -> None:
    affine = np.diag([1.0, 1.0, 2.0, 1.0])
    base = np.zeros((20, 20, 10), dtype=np.uint8)
    base[4:10, 4:10, 2:6] = 1  # left label: 6*6*4 = 144 vox
    base[10:16, 4:10, 2:6] = 2  # right label: 6*6*4 = 144 vox

    cand_full = (base > 0).astype(np.uint8)
    cand_left_only = (base == 1).astype(np.uint8)

    p_base = tmp_path / "base.nii.gz"
    p_full = tmp_path / "cand_full.nii.gz"
    p_left = tmp_path / "cand_left.nii.gz"
    save_nifti_deterministic(base, affine, p_base, dtype=np.uint8)
    save_nifti_deterministic(cand_full, affine, p_full, dtype=np.uint8)
    save_nifti_deterministic(cand_left_only, affine, p_left, dtype=np.uint8)

    # Default merges labels > 0 (so {1, 2} matches binary union 100%)
    res_eq = evaluate_masks(p_base, p_full)
    assert res_eq["dice"] == 1.0
    assert res_eq["iou"] == 1.0
    assert res_eq["resampled"] is False
    assert res_eq["baseline_volume_cm3"] == pytest.approx(288 * 2.0 / 1000.0, abs=1e-4)
    assert res_eq["volume_diff_cm3"] == 0.0

    # Explicit label filter {1} matches left-only binary mask perfectly
    res_l1 = evaluate_masks(p_base, p_left, baseline_labels=[1])
    assert res_l1["dice"] == 1.0
    assert res_l1["iou"] == 1.0
    assert res_l1["baseline_volume_cm3"] == pytest.approx(144 * 2.0 / 1000.0, abs=1e-4)

    # Explicit {1,2} vs {1} yields Dice = 2*144 / (288+144) = 2/3
    res_half = evaluate_masks(p_base, p_left, baseline_labels=[1, 2])
    assert res_half["dice"] == pytest.approx(2.0 / 3.0, abs=1e-4)
    assert res_half["iou"] == pytest.approx(0.5, abs=1e-4)
    assert res_half["volume_diff_cm3"] == pytest.approx(-144 * 2.0 / 1000.0, abs=1e-4)


def test_evaluate_masks_cross_grid_resampling(tmp_path: Path) -> None:
    aff_fine = np.diag([1.0, 1.0, 1.0, 1.0])
    # Center-aligned 2x downsampled grid: coarse voxel i maps to fine center 2*i + 0.5
    aff_coarse = np.array(
        [
            [2.0, 0.0, 0.0, 0.5],
            [0.0, 2.0, 0.0, 0.5],
            [0.0, 0.0, 2.0, 0.5],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )

    base_mask = np.zeros((32, 32, 32), dtype=np.uint8)
    base_mask[8:24, 8:24, 8:24] = 1
    cand_mask = np.zeros((16, 16, 16), dtype=np.uint8)
    cand_mask[4:12, 4:12, 4:12] = 1

    p_base = tmp_path / "fine.nii.gz"
    p_cand = tmp_path / "coarse.nii.gz"
    save_nifti_deterministic(base_mask, aff_fine, p_base, dtype=np.uint8)
    save_nifti_deterministic(cand_mask, aff_coarse, p_cand, dtype=np.uint8)

    res = evaluate_masks(p_base, p_cand)
    assert res["resampled"] is True
    assert res["dice"] == pytest.approx(1.0, abs=1e-4)
    assert res["baseline_volume_cm3"] == pytest.approx(16**3 / 1000.0, abs=1e-3)
    assert res["candidate_volume_cm3"] == pytest.approx(8**3 * 8.0 / 1000.0, abs=1e-3)

    bmin, bmax = compute_mask_bbox_ras(base_mask.shape, aff_fine, base_mask)
    assert np.allclose(bmin, [8.0, 8.0, 8.0])
    assert np.allclose(bmax, [23.0, 23.0, 23.0])


def test_evaluate_meshes_metrics(tmp_path: Path) -> None:
    shape = (48, 48, 48)
    affine = np.eye(4, dtype=np.float64)
    affine[:3, 3] = [-24.0, -24.0, -24.0]
    m1 = make_sphere_mask(shape, affine, (0.0, 0.0, 0.0), 10.0)
    m2 = make_sphere_mask(shape, affine, (0.0, 0.0, 0.0), 12.0)

    p1 = export_stl_ras(mask_to_mesh_ras(m1, affine), tmp_path / "s1.stl")
    p2 = export_stl_ras(mask_to_mesh_ras(m2, affine), tmp_path / "s2.stl")

    res = evaluate_meshes(p1, p2)
    assert res["comparison_type"] == "MESH_STL"
    assert res["baseline_is_watertight"] is True
    assert res["candidate_is_watertight"] is True
    assert res["candidate_volume_cm3"] > res["baseline_volume_cm3"]
    assert res["volume_diff_cm3"] > 0
    assert res["surface_area_diff_cm2"] > 0
    assert res["face_count_diff"] > 0
