"""Golden geometry, deterministic I/O, preview resampling, and layer hygiene tests."""

from __future__ import annotations

import ast
import gzip
import struct
import time
from pathlib import Path

import nibabel as nib
import numpy as np
import pytest
import trimesh

from medrecon_engine.core.exceptions import EmptyMaskError
from medrecon_engine.core.geometry import mask_to_mesh_ras
from medrecon_engine.core.io import (
    STL_RAS_HEADER,
    compute_sha256,
    export_stl_ras,
    save_nifti_deterministic,
    to_int16_safe,
)
from medrecon_engine.core.preview import compute_preview_grid, generate_preview_nifti
from tests.fixtures.synthetic import make_sphere_mask, sphere_volume_cm3


def test_sphere_isotropic_golden() -> None:
    radius_mm = 20.0
    shape = (64, 64, 64)
    affine = np.array(
        [
            [1.0, 0.0, 0.0, -32.0],
            [0.0, 1.0, 0.0, -32.0],
            [0.0, 0.0, 1.0, -32.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    center = (0.0, 0.0, 0.0)
    mask = make_sphere_mask(shape, affine, center, radius_mm)

    mesh = mask_to_mesh_ras(mask, affine)

    assert mesh.is_watertight
    assert mesh.volume > 0.0
    expected_cm3 = sphere_volume_cm3(radius_mm)
    actual_cm3 = mesh.volume / 1000.0
    rel_err = abs(actual_cm3 - expected_cm3) / expected_cm3
    assert rel_err < 0.02, f"isotropic sphere volume rel_err={rel_err:.4%}"

    mins, maxs = mesh.bounds
    assert np.allclose(mins, np.array(center) - radius_mm, atol=1.5)
    assert np.allclose(maxs, np.array(center) + radius_mm, atol=1.5)


def test_sphere_anisotropic_golden() -> None:
    radius_mm = 20.0
    shape = (80, 80, 32)
    affine = np.array(
        [
            [0.7, 0.0, 0.0, 15.0],
            [0.0, 0.7, 0.0, -40.0],
            [0.0, 0.0, 2.5, 100.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    center = nib.affines.apply_affine(affine, (np.array(shape) - 1) / 2.0)
    mask = make_sphere_mask(shape, affine, tuple(center), radius_mm)

    mesh = mask_to_mesh_ras(mask, affine)

    assert mesh.is_watertight
    assert mesh.volume > 0.0
    expected_cm3 = sphere_volume_cm3(radius_mm)
    actual_cm3 = mesh.volume / 1000.0
    rel_err = abs(actual_cm3 - expected_cm3) / expected_cm3
    assert rel_err < 0.02, f"anisotropic sphere volume rel_err={rel_err:.4%}"


def test_sphere_negative_det_affine_golden() -> None:
    radius_mm = 20.0
    shape = (64, 64, 64)
    affine = np.array(
        [
            [-1.0, 0.0, 0.0, 32.0],
            [0.0, 1.0, 0.0, -32.0],
            [0.0, 0.0, 1.0, -32.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    assert np.linalg.det(affine[:3, :3]) < 0.0
    center = (0.0, 0.0, 0.0)
    mask = make_sphere_mask(shape, affine, center, radius_mm)

    mesh = mask_to_mesh_ras(mask, affine)

    assert mesh.is_watertight
    assert mesh.volume > 0.0, "negative determinant affine must still yield positive outward volume"
    expected_cm3 = sphere_volume_cm3(radius_mm)
    actual_cm3 = mesh.volume / 1000.0
    rel_err = abs(actual_cm3 - expected_cm3) / expected_cm3
    assert rel_err < 0.02, f"negative det sphere volume rel_err={rel_err:.4%}"

    assert np.linalg.norm(mesh.centroid - np.array(center)) < 0.5


def test_empty_mask_raises_empty_mask_error() -> None:
    mask = np.zeros((16, 16, 16), dtype=np.uint8)
    affine = np.eye(4, dtype=np.float64)

    with pytest.raises(EmptyMaskError) as exc_info:
        mask_to_mesh_ras(mask, affine)

    assert exc_info.value.code == "EMPTY_MASK"


def test_preview_grid_per_axis_and_center_alignment(tmp_path: Path) -> None:
    # Thick-slice CT: Z must NOT be halved
    thick_shape = (512, 512, 80)
    # Mild rotation around Z + anisotropic spacing + offset origin
    theta = np.deg2rad(10.0)
    rot = np.array(
        [
            [np.cos(theta), -np.sin(theta), 0.0],
            [np.sin(theta), np.cos(theta), 0.0],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    thick_affine = np.eye(4, dtype=np.float64)
    thick_affine[:3, :3] = rot @ np.diag([0.7, 0.7, 2.5])
    thick_affine[:3, 3] = [-180.0, -160.0, -100.0]

    new_shape, new_affine = compute_preview_grid(thick_shape, thick_affine, max_dim=256)
    assert new_shape == (256, 256, 80)

    old_center = nib.affines.apply_affine(thick_affine, (np.array(thick_shape) - 1) / 2.0)
    new_center = nib.affines.apply_affine(new_affine, (np.array(new_shape) - 1) / 2.0)
    assert np.linalg.norm(old_center - new_center) < 1e-4

    # Thin-slice CT: all axes capped at 256
    thin_shape = (512, 512, 300)
    thin_affine = np.diag([0.7, 0.7, 0.8, 1.0])
    thin_new_shape, thin_new_affine = compute_preview_grid(thin_shape, thin_affine, max_dim=256)
    assert thin_new_shape == (256, 256, 256)

    old_thin_center = nib.affines.apply_affine(thin_affine, (np.array(thin_shape) - 1) / 2.0)
    new_thin_center = nib.affines.apply_affine(thin_new_affine, (np.array(thin_new_shape) - 1) / 2.0)
    assert np.linalg.norm(old_thin_center - new_thin_center) < 1e-4

    # End-to-end preview generation on CT and binary mask
    src_shape = (64, 64, 32)
    src_affine = np.diag([1.0, 1.0, 2.0, 1.0])
    src_affine[:3, 3] = [-32.0, -32.0, -32.0]
    mask = make_sphere_mask(src_shape, src_affine, (0.0, 0.0, 0.0), 15.0)
    ct = np.where(mask > 0, 500.0, -900.0).astype(np.float32)

    ct_path = tmp_path / "ct.nii.gz"
    mask_path = tmp_path / "mask.nii.gz"
    ct_prev_path = tmp_path / "ct.preview.nii.gz"
    mask_prev_path = tmp_path / "mask.preview.nii.gz"

    save_nifti_deterministic(ct, src_affine, ct_path, dtype=np.int16)
    save_nifti_deterministic(mask, src_affine, mask_path, dtype=np.uint8)

    grid = generate_preview_nifti(ct_path, ct_prev_path, is_mask=False, max_dim=32)
    generate_preview_nifti(mask_path, mask_prev_path, target_grid=grid, is_mask=True, max_dim=32)

    ct_prev_img = nib.load(str(ct_prev_path))
    mask_prev_img = nib.load(str(mask_prev_path))
    assert ct_prev_img.get_data_dtype() == np.dtype(np.int16)
    assert mask_prev_img.get_data_dtype() == np.dtype(np.uint8)
    mask_vals = set(np.unique(np.asarray(mask_prev_img.dataobj)).tolist())
    assert mask_vals.issubset({0, 1})
    assert np.allclose(ct_prev_img.affine, mask_prev_img.affine, atol=1e-5)


def test_save_nifti_deterministic_and_int16_safety(tmp_path: Path) -> None:
    arr = np.arange(8 * 8 * 8, dtype=np.float32).reshape((8, 8, 8)) - 200.0
    affine = np.array(
        [
            [0.8, 0.0, 0.0, -10.0],
            [0.0, 0.8, 0.0, 20.0],
            [0.0, 0.0, 1.5, -5.0],
            [0.0, 0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )
    p1 = tmp_path / "first_name.nii.gz"
    p2 = tmp_path / "second_different_name.nii.gz"

    save_nifti_deterministic(arr, affine, p1, dtype=np.int16)
    time.sleep(1.1)
    save_nifti_deterministic(arr, affine, p2, dtype=np.int16)

    assert compute_sha256(p1) == compute_sha256(p2)

    img = nib.load(str(p1))
    assert int(img.header["sform_code"]) == 1
    assert int(img.header["qform_code"]) == 1
    assert np.allclose(img.get_sform(), affine, atol=1e-5)
    assert np.allclose(img.get_qform(), affine, atol=1e-5)
    # In nibabel 5.x, scl_slope/scl_inter are written literally as (1.0, 0.0) on disk,
    # while nib.load() moves them into img.dataobj.slope/inter and clears header fields.
    with gzip.open(p1, "rb") as gz:
        raw_hdr = gz.read(348)
    assert struct.unpack("<ff", raw_hdr[112:120]) == (1.0, 0.0)
    assert img.dataobj.slope == 1.0
    assert img.dataobj.inter == 0.0
    assert bytes(img.header["descrip"]).rstrip(b"\x00") == b""

    raw_vals = np.array([40000.0, -40000.0, np.nan, 0.6, -0.6], dtype=np.float32)
    safe_vals = to_int16_safe(raw_vals)
    assert safe_vals.dtype == np.int16
    assert np.array_equal(safe_vals, np.array([32767, -32768, -1024, 1, -1], dtype=np.int16))


def test_export_stl_ras_header(tmp_path: Path) -> None:
    shape = (32, 32, 32)
    affine = np.eye(4, dtype=np.float64)
    affine[:3, 3] = [-16.0, -16.0, -16.0]
    mask = make_sphere_mask(shape, affine, (0.0, 0.0, 0.0), 10.0)
    mesh = mask_to_mesh_ras(mask, affine)

    stl_path = tmp_path / "sphere_ras.stl"
    export_stl_ras(mesh, stl_path)

    raw_header = stl_path.read_bytes()[:80]
    assert len(raw_header) == 80
    assert raw_header == STL_RAS_HEADER
    assert raw_header.startswith(b"MedRecon binary STL SPACE=RAS")
    assert not raw_header.lower().startswith(b"solid")

    reloaded = trimesh.load(str(stl_path), force="mesh")
    assert len(reloaded.faces) == len(mesh.faces)
    assert reloaded.volume > 0.0


def test_engine_layer_hygiene() -> None:
    repo_root = Path(__file__).resolve().parents[1]
    engine_pkg = repo_root / "medrecon_engine"
    forbidden_roots = {"SimpleITK", "fastapi", "sqlalchemy", "celery", "redis"}
    scan_dirs = [engine_pkg / "core", engine_pkg / "operators", engine_pkg / "evaluation"]

    for scan_dir in scan_dirs:
        if not scan_dir.exists():
            continue
        for py_file in scan_dir.rglob("*.py"):
            source = py_file.read_text(encoding="utf-8")
            assert "nib.save(" not in source, f"Forbidden nib.save() in {py_file}"
            assert "sitk.WriteImage(" not in source, f"Forbidden sitk.WriteImage() in {py_file}"

            tree = ast.parse(source, filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        root = alias.name.split(".")[0]
                        assert root not in forbidden_roots, f"Forbidden import {alias.name} in {py_file}"
                elif isinstance(node, ast.ImportFrom) and node.module:
                    root = node.module.split(".")[0]
                    assert root not in forbidden_roots, f"Forbidden import {node.module} in {py_file}"
