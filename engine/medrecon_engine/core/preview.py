"""Per-axis preview downsampling and world-space aligned resampling."""

from __future__ import annotations

from pathlib import Path

import nibabel as nib
import nibabel.processing as nib_proc
import numpy as np

from medrecon_engine.core.io import load_mask_uint8, load_nifti_float32, save_nifti_deterministic


def compute_preview_grid(
    old_shape: tuple[int, int, int],
    old_affine: np.ndarray,
    max_dim: int = 256,
) -> tuple[tuple[int, int, int], np.ndarray]:
    """Compute a per-axis downsampled grid preserving physical FOV and center.

    Formula (blueprint v2.5 §4.2):
      new_shape_i = min(old_shape_i, max_dim)
      scale_i = old_shape_i / new_shape_i
      new_affine[:3, :3] = old_affine[:3, :3] @ diag(scale)
      new_affine[:3, 3] = old_affine[:3, 3] + 0.5 * (old_affine[:3, :3] @ (scale - 1))
    """
    if len(old_shape) != 3:
        raise ValueError(f"Expected 3D volume shape, got {old_shape}")
    old_arr = np.asarray(old_shape, dtype=np.int64)
    old_aff = np.asarray(old_affine, dtype=np.float64)

    new_arr = np.minimum(old_arr, int(max_dim))
    scale = old_arr.astype(np.float64) / new_arr.astype(np.float64)

    new_affine = np.eye(4, dtype=np.float64)
    new_affine[:3, :3] = old_aff[:3, :3] @ np.diag(scale)
    new_affine[:3, 3] = old_aff[:3, 3] + 0.5 * (old_aff[:3, :3] @ (scale - 1.0))

    new_shape = (int(new_arr[0]), int(new_arr[1]), int(new_arr[2]))
    return new_shape, new_affine


def resample_volume_to_grid(
    src_img: nib.Nifti1Image,
    target_shape: tuple[int, int, int],
    target_affine: np.ndarray,
    *,
    is_mask: bool,
) -> nib.Nifti1Image:
    """Resample a NIfTI volume/mask onto a target grid using nibabel.processing."""
    order = 0 if is_mask else 1
    cval = 0 if is_mask else -1024
    return nib_proc.resample_from_to(
        src_img,
        (target_shape, np.asarray(target_affine, dtype=np.float64)),
        order=order,
        cval=cval,
    )


def generate_preview_nifti(
    src_path: Path,
    out_path: Path,
    *,
    target_grid: tuple[tuple[int, int, int], np.ndarray] | None = None,
    is_mask: bool = False,
    max_dim: int = 256,
) -> tuple[tuple[int, int, int], np.ndarray]:
    """Generate a deterministic preview .nii.gz aligned with target_grid (or computed per-axis)."""
    if is_mask:
        data, affine = load_mask_uint8(Path(src_path))
    else:
        data, affine = load_nifti_float32(Path(src_path))

    src_img = nib.Nifti1Image(data, affine)
    if target_grid is None:
        target_shape, target_affine = compute_preview_grid(
            (data.shape[0], data.shape[1], data.shape[2]),
            affine,
            max_dim=max_dim,
        )
    else:
        target_shape, target_affine = target_grid

    resampled = resample_volume_to_grid(src_img, target_shape, target_affine, is_mask=is_mask)
    out_dtype = np.uint8 if is_mask else np.int16
    out_data = np.asarray(resampled.dataobj)
    save_nifti_deterministic(out_data, target_affine, Path(out_path), dtype=out_dtype)
    return target_shape, np.asarray(target_affine, dtype=np.float64)
