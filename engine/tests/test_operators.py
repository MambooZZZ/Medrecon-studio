"""Unit tests for all 9 Must operators on compact synthetic 32^3 fixtures."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import nibabel as nib
import numpy as np
import pytest
import trimesh

from medrecon_engine.core.exceptions import EmptyMaskError, VolumeTooLargeError
from medrecon_engine.core.io import (
    STL_RAS_HEADER,
    load_mask_uint8,
    load_nifti_float32,
    save_nifti_deterministic,
)
from medrecon_engine.operators import (
    DenoiseOperator,
    HuClipOperator,
    IsotropicResampleOperator,
    MarchingCubesOperator,
    MaskLogicOperator,
    MeshDecimateAndExportOperator,
    MeshSmoothOperator,
    MorphLccOperator,
    ThresholdHuOperator,
)


class _DummyCtx:
    def __init__(self, work_dir: Path) -> None:
        self.work_dir = work_dir
        self.logger = logging.getLogger("test")
        work_dir.mkdir(parents=True, exist_ok=True)

    def report_progress(self, fraction: float, message: str = "") -> None:
        assert 0.0 <= fraction <= 1.0

    def check_cancelled(self) -> None:
        return None


def _make_ct(tmp_path: Path, name: str, arr: np.ndarray, affine: np.ndarray) -> Path:
    path = tmp_path / name
    save_nifti_deterministic(arr, affine, path, dtype=np.int16)
    return path


def _make_mask(tmp_path: Path, name: str, arr: np.ndarray, affine: np.ndarray) -> Path:
    path = tmp_path / name
    save_nifti_deterministic(arr.astype(np.uint8), affine, path, dtype=np.uint8)
    return path


def test_hu_clip_and_denoise(tmp_path: Path) -> None:
    arr = np.full((24, 24, 16), -1000.0, dtype=np.float32)
    arr[0, 0, 0] = -3024.0
    arr[6:14, 6:14, 4:12] = 500.0
    arr[10, 10, 8] = 4000.0  # single-voxel spike inside block
    affine = np.diag([1.0, 1.0, 2.0, 1.0])
    ct_path = _make_ct(tmp_path, "ct.nii.gz", arr, affine)

    clip_op = HuClipOperator()
    clipped = clip_op.run(
        {"volume": ct_path},
        clip_op.params_schema(min_hu=-1024.0, max_hu=1500.0),
        _DummyCtx(tmp_path / "clip"),
    )["volume"]
    c_data, c_aff = load_nifti_float32(clipped)
    assert float(np.min(c_data)) == -1024.0
    assert float(np.max(c_data)) == 1500.0
    assert np.allclose(c_aff, affine)

    den_op = DenoiseOperator()
    med_out = den_op.run(
        {"volume": clipped},
        den_op.params_schema(method="median", radius=1),
        _DummyCtx(tmp_path / "med"),
    )["volume"]
    m_data, m_aff = load_nifti_float32(med_out)
    assert m_data[0, 0, 0] == -1000.0  # single-voxel corner outlier removed
    assert m_data[10, 10, 8] == 500.0  # single-voxel interior spike removed
    assert np.allclose(m_aff, affine)

    gau_out = den_op.run(
        {"volume": clipped},
        den_op.params_schema(method="gaussian", sigma_mm=1.0),
        _DummyCtx(tmp_path / "gau"),
    )["volume"]
    g_data, g_aff = load_nifti_float32(gau_out)
    assert g_data.shape == arr.shape
    assert np.allclose(g_aff, affine)


def test_isotropic_resample_and_oom_guard(tmp_path: Path) -> None:
    arr = np.full((32, 32, 16), -1000.0, dtype=np.float32)
    arr[8:24, 8:24, 4:12] = 400.0
    affine = np.diag([0.75, 0.75, 2.0, 1.0])
    ct_path = _make_ct(tmp_path, "aniso.nii.gz", arr, affine)

    op = IsotropicResampleOperator()
    out = op.run(
        {"volume": ct_path},
        op.params_schema(target_spacing_mm=1.5),
        _DummyCtx(tmp_path / "iso"),
    )["volume"]
    r_data, r_aff = load_nifti_float32(out)
    r_spacing = nib.affines.voxel_sizes(r_aff)
    assert np.allclose(r_spacing, [1.5, 1.5, 1.5], atol=0.1)
    assert r_data.shape == (16, 16, 21)

    # Guard against oversized allocation BEFORE allocating memory.
    huge_aff = np.diag([50.0, 50.0, 50.0, 1.0])
    tiny = _make_ct(tmp_path, "huge_fov.nii.gz", np.zeros((16, 16, 16), dtype=np.float32), huge_aff)
    with pytest.raises(VolumeTooLargeError) as exc_info:
        op.run(
            {"volume": tiny},
            op.params_schema(target_spacing_mm=0.5),
            _DummyCtx(tmp_path / "huge_out"),
        )
    assert exc_info.value.code == "VOLUME_TOO_LARGE"


def test_threshold_and_mask_logic_cross_grid(tmp_path: Path) -> None:
    arr = np.full((24, 24, 16), -900.0, dtype=np.float32)
    arr[6:18, 6:18, 4:12] = 400.0
    aff_a = np.diag([1.0, 1.0, 2.0, 1.0])
    ct_a = _make_ct(tmp_path, "ct_a.nii.gz", arr, aff_a)

    th_op = ThresholdHuOperator()
    mask_a = th_op.run(
        {"volume": ct_a},
        th_op.params_schema(mode="manual", lower_hu=200.0, upper_hu=600.0),
        _DummyCtx(tmp_path / "th_man"),
    )["mask"]
    ma, _ = load_mask_uint8(mask_a)
    assert int(np.count_nonzero(ma)) == 12 * 12 * 8

    # Constant volume with Otsu safely produces empty mask.
    const_ct = _make_ct(tmp_path, "const.nii.gz", np.full((8, 8, 8), -1000.0), np.eye(4))
    empty_otsu = th_op.run(
        {"volume": const_ct},
        th_op.params_schema(mode="otsu"),
        _DummyCtx(tmp_path / "th_otsu"),
    )["mask"]
    eo, _ = load_mask_uint8(empty_otsu)
    assert int(np.count_nonzero(eo)) == 0

    # mask_b lives on a coarser grid covering a subset of physical space.
    mb_arr = np.ones((12, 12, 16), dtype=np.uint8)
    aff_b = np.diag([2.0, 2.0, 2.0, 1.0])
    aff_b[0, 3] = 6.0
    mask_b = _make_mask(tmp_path, "mask_b.nii.gz", mb_arr, aff_b)

    logic_op = MaskLogicOperator()
    and_out = logic_op.run(
        {"mask_a": mask_a, "mask_b": mask_b},
        logic_op.params_schema(operation="AND"),
        _DummyCtx(tmp_path / "and"),
    )["mask"]
    and_arr, and_aff = load_mask_uint8(and_out)
    assert and_arr.shape == ma.shape
    assert np.allclose(and_aff, aff_a)
    assert int(np.count_nonzero(and_arr)) > 0

    sub_out = logic_op.run(
        {"mask_a": mask_a, "mask_b": mask_a},
        logic_op.params_schema(operation="SUB"),
        _DummyCtx(tmp_path / "sub"),
    )["mask"]
    assert int(np.count_nonzero(load_mask_uint8(sub_out)[0])) == 0


def test_morph_lcc_default_none_vs_xy_and_hole_fill(tmp_path: Path) -> None:
    op = MorphLccOperator()
    assert op.params_schema().remove_border_axes == "none"

    mask = np.zeros((24, 24, 16), dtype=np.uint8)
    # Component touching X border (e.g., body mask extending to FOV edge)
    mask[0:6, 8:14, 4:10] = 1
    # Interior hollow cube (to test axial 2D hole fill)
    mask[12:20, 10:18, 5:11] = 1
    mask[15:17, 13:15, 7:9] = 0
    # Tiny noise speck
    mask[20, 2, 14] = 1
    src = _make_mask(tmp_path, "morph_in.nii.gz", mask, np.eye(4))

    # Default "none" preserves border-touching component.
    out_none = op.run(
        {"mask": src},
        op.params_schema(min_volume_mm3=5.0, fill_holes_2d=True),
        _DummyCtx(tmp_path / "m_none"),
    )["mask"]
    none_arr, _ = load_mask_uint8(out_none)
    assert none_arr[0, 10, 6] == 1
    assert none_arr[20, 2, 14] == 0
    assert none_arr[15, 13, 7] == 1  # interior hole filled axially

    # "xy" strips the X-border component while preserving the interior cube.
    out_xy = op.run(
        {"mask": src},
        op.params_schema(remove_border_axes="xy", min_volume_mm3=5.0, closing_radius=1),
        _DummyCtx(tmp_path / "m_xy"),
    )["mask"]
    xy_arr, _ = load_mask_uint8(out_xy)
    assert xy_arr[0, 10, 6] == 0
    assert xy_arr[13, 11, 6] == 1


def test_reconstruct_smooth_decimate_pipeline(tmp_path: Path) -> None:
    mask = np.zeros((32, 32, 32), dtype=np.uint8)
    mask[8:24, 8:24, 8:24] = 1
    mask_path = _make_mask(tmp_path, "cube.nii.gz", mask, np.eye(4))

    mc_op = MarchingCubesOperator()
    mc_out = mc_op.run(
        {"mask": mask_path},
        mc_op.params_schema(),
        _DummyCtx(tmp_path / "mc"),
    )["mesh"]
    assert mc_out.read_bytes()[:80] == STL_RAS_HEADER

    # Empty mask raises EMPTY_MASK
    empty_path = _make_mask(tmp_path, "empty.nii.gz", np.zeros((8, 8, 8), dtype=np.uint8), np.eye(4))
    with pytest.raises(EmptyMaskError) as exc_info:
        mc_op.run({"mask": empty_path}, mc_op.params_schema(), _DummyCtx(tmp_path / "mc_empty"))
    assert exc_info.value.code == "EMPTY_MASK"

    sm_op = MeshSmoothOperator()
    sm_out = sm_op.run(
        {"mesh": mc_out},
        sm_op.params_schema(iterations=5),
        _DummyCtx(tmp_path / "sm"),
    )["mesh"]
    sm_mesh = trimesh.load(str(sm_out), force="mesh")
    assert len(sm_mesh.faces) > 0

    dec_op = MeshDecimateAndExportOperator()
    dec_res = dec_op.run(
        {"mesh": sm_out},
        dec_op.params_schema(max_faces=50000, target_reduction=0.4),
        _DummyCtx(tmp_path / "dec"),
    )
    assert dec_res["mesh"].read_bytes()[:80] == STL_RAS_HEADER
    metrics = json.loads(dec_res["metrics"].read_text(encoding="utf-8"))
    assert metrics["decimated"] is True
    assert metrics["face_count_after"] < metrics["face_count_before"]
    assert metrics["pre_decimation_volume_cm3"] is not None
