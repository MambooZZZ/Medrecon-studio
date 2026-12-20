"""Synthetic 3D binary mask fixtures for golden geometry tests."""

from __future__ import annotations

import math

import nibabel as nib
import numpy as np


def make_sphere_mask(
    shape: tuple[int, int, int],
    affine: np.ndarray,
    center_ras_mm: tuple[float, float, float],
    radius_mm: float,
) -> np.ndarray:
    """Create a uint8 binary sphere mask defined in RAS+ millimeter world space."""
    nx, ny, nz = shape
    ii, jj, kk = np.meshgrid(
        np.arange(nx, dtype=np.float64),
        np.arange(ny, dtype=np.float64),
        np.arange(nz, dtype=np.float64),
        indexing="ij",
    )
    coords_vox = np.stack([ii, jj, kk], axis=-1)
    coords_ras = nib.affines.apply_affine(affine, coords_vox)
    center = np.asarray(center_ras_mm, dtype=np.float64)
    dist = np.linalg.norm(coords_ras - center, axis=-1)
    return (dist <= radius_mm).astype(np.uint8)


def sphere_volume_cm3(radius_mm: float) -> float:
    """Analytic sphere volume in cm^3 given radius in mm."""
    return (4.0 / 3.0) * math.pi * (radius_mm**3) / 1000.0
