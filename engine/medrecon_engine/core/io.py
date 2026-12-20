"""Deterministic NIfTI and RAS+ binary STL I/O utilities."""

from __future__ import annotations

import gzip
import hashlib
import os
import tempfile
from pathlib import Path
from typing import Any

import nibabel as nib
import numpy as np
import trimesh

STL_RAS_HEADER: bytes = b"MedRecon binary STL SPACE=RAS".ljust(80, b"\x00")[:80]


def to_int16_safe(data: np.ndarray) -> np.ndarray:
    """Safely convert numeric array to int16 without wrap-around overflow."""
    arr = np.asarray(data, dtype=np.float32)
    arr = np.nan_to_num(arr, nan=-1024.0, posinf=32767.0, neginf=-32768.0)
    arr = np.rint(arr)
    arr = np.clip(arr, -32768.0, 32767.0)
    return arr.astype(np.int16)


def to_uint8_mask(data: np.ndarray) -> np.ndarray:
    """Safely convert label/mask array to uint8."""
    arr = np.asarray(data, dtype=np.float32)
    arr = np.nan_to_num(arr, nan=0.0, posinf=255.0, neginf=0.0)
    arr = np.rint(arr)
    arr = np.clip(arr, 0.0, 255.0)
    return arr.astype(np.uint8)


def load_nifti_float32(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Load a NIfTI volume as float32 (i, j, k) array paired with its 4x4 affine."""
    img = nib.load(str(path))
    data = np.asarray(img.get_fdata(dtype=np.float32), dtype=np.float32)
    affine = np.asarray(img.affine, dtype=np.float64)
    return data, affine


def load_mask_uint8(path: Path) -> tuple[np.ndarray, np.ndarray]:
    """Load a NIfTI label mask as uint8 (i, j, k) array paired with its 4x4 affine."""
    img = nib.load(str(path))
    raw = img.get_fdata(dtype=np.float32)
    return to_uint8_mask(raw), np.asarray(img.affine, dtype=np.float64)


def canonicalize_to_ras(data: np.ndarray, affine: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Reorient volume array and affine to closest canonical RAS+ coordinate frame."""
    img = nib.Nifti1Image(np.asarray(data), np.asarray(affine, dtype=np.float64))
    canon = nib.as_closest_canonical(img)
    return np.asarray(canon.dataobj), np.asarray(canon.affine, dtype=np.float64)


def _atomic_write_bytes(out_path: Path, payload: bytes) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=out_path.suffix, dir=str(out_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
        os.replace(tmp_path, out_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return out_path


def save_nifti_deterministic(
    data: np.ndarray,
    affine: np.ndarray,
    out_path: Path,
    dtype: Any = np.float32,
) -> Path:
    """Save a NIfTI .nii.gz deterministically with fresh header and gzip mtime=0.

    Guarantees:
    - Fresh Nifti1Header (no leaked descrip/aux_file/scaling metadata)
    - Explicit scl_slope=1.0, scl_inter=0.0
    - Synchronized sform and qform (code=1)
    - gzip filename="" and mtime=0 for reproducible SHA-256 hashes
    - Atomic write via temporary file + os.replace
    """
    target_dtype = np.dtype(dtype)
    if target_dtype == np.dtype(np.int16):
        arr = to_int16_safe(data)
    elif target_dtype == np.dtype(np.uint8):
        arr = to_uint8_mask(data)
    else:
        arr = np.asarray(data, dtype=target_dtype)

    affine_f64 = np.asarray(affine, dtype=np.float64)
    img = nib.Nifti1Image(arr, affine_f64)
    img.header.set_data_dtype(target_dtype)
    img.header.set_slope_inter(1.0, 0.0)
    img.set_sform(affine_f64, code=1)
    img.set_qform(affine_f64, code=1)
    img.header["descrip"] = b""
    img.header["aux_file"] = b""
    img.header["intent_name"] = b""

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".nii.gz", dir=str(out_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as raw_f:
            with gzip.GzipFile(filename="", mode="wb", fileobj=raw_f, mtime=0, compresslevel=6) as gz:
                fh = nib.FileHolder(fileobj=gz)
                img.to_file_map({"header": fh, "image": fh})
        os.replace(tmp_path, out_path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return out_path


def export_stl_ras(mesh: trimesh.Trimesh, out_path: Path) -> Path:
    """Export binary STL with 80-byte SPACE=RAS header (never starting with 'solid')."""
    stl_bytes = trimesh.exchange.stl.export_stl(mesh)
    out_bytes = STL_RAS_HEADER + stl_bytes[80:]
    return _atomic_write_bytes(Path(out_path), out_bytes)


def compute_sha256(path: Path) -> str:
    """Compute SHA-256 hex digest of a file using streaming chunks."""
    hasher = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()
