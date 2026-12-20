"""Offline Week 1 Day 1-2 geometry & coordinate verification spike (zero DB/Web/Queue)."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import urllib.request
from pathlib import Path
from typing import Any

import nibabel as nib
import nrrd
import numpy as np

from medrecon_engine.core.geometry import decimate_mesh_safe, mask_to_mesh_ras
from medrecon_engine.core.io import (
    STL_RAS_HEADER,
    canonicalize_to_ras,
    compute_sha256,
    export_stl_ras,
    load_nifti_float32,
    save_nifti_deterministic,
)
from medrecon_engine.core.preview import generate_preview_nifti

CTCHEST_URL = (
    "https://github.com/Slicer/SlicerTestingData/releases/download/"
    "SHA256/4507b664690840abb6cb9af2d919377ffc4ef75b167cb6fd0f747befdb12e38e"
)
CTCHEST_SHA256 = "4507b664690840abb6cb9af2d919377ffc4ef75b167cb6fd0f747befdb12e38e"


def download_ctchest(download_dir: Path) -> Path:
    """Download 3D Slicer CT-chest.nrrd if missing and verify SHA-256."""
    download_dir.mkdir(parents=True, exist_ok=True)
    target = download_dir / "CT-chest.nrrd"
    if target.exists():
        digest = compute_sha256(target)
        if digest == CTCHEST_SHA256:
            print(f"[INFO] Using cached {target} (SHA-256 verified)")
            return target
        print(f"[WARN] Cached {target} SHA-256 mismatch ({digest}), re-downloading...")
        target.unlink()

    print(f"[INFO] Downloading CT-chest.nrrd from {CTCHEST_URL} ...")
    tmp = target.with_suffix(".nrrd.part")
    try:
        urllib.request.urlretrieve(CTCHEST_URL, str(tmp))
        digest = compute_sha256(tmp)
        if digest != CTCHEST_SHA256:
            raise RuntimeError(f"CT-chest.nrrd SHA-256 mismatch: expected {CTCHEST_SHA256}, got {digest}")
        tmp.replace(target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    print(f"[INFO] Downloaded and verified {target} ({target.stat().st_size / 1e6:.2f} MB)")
    return target


def load_nrrd_as_ras(path: Path) -> tuple[np.ndarray, np.ndarray, str]:
    """Read NRRD via pynrrd and convert its affine into canonical RAS+ mm."""
    data, header = nrrd.read(str(path))
    if data.ndim != 3:
        raise ValueError(f"Expected 3D NRRD volume, got shape {data.shape}")

    space_dirs_raw = header.get("space directions")
    if space_dirs_raw is None:
        raise ValueError("NRRD header missing 'space directions'")
    # In NRRD, row k of space_directions is the world step vector for voxel axis k.
    # For NIfTI affine (affine @ [i,j,k,1]^T), columns correspond to voxel axes.
    space_directions = np.asarray(space_dirs_raw, dtype=np.float64)
    if space_directions.shape != (3, 3):
        raise ValueError(f"Expected (3, 3) space directions, got {space_directions.shape}")

    origin_raw = header.get("space origin", [0.0, 0.0, 0.0])
    origin = np.asarray(origin_raw, dtype=np.float64)

    affine = np.eye(4, dtype=np.float64)
    affine[:3, :3] = space_directions.T
    affine[:3, 3] = origin

    source_space = str(header.get("space", "unknown")).strip().lower()
    if "left-posterior-superior" in source_space or source_space == "lps":
        affine = np.diag([-1.0, -1.0, 1.0, 1.0]) @ affine
    elif "left-anterior-superior" in source_space or source_space == "las":
        affine = np.diag([-1.0, 1.0, 1.0, 1.0]) @ affine
    elif "right-anterior-superior" in source_space or source_space == "ras":
        pass
    else:
        print(f"[WARN] Unrecognized NRRD space '{source_space}', assuming RAS as-is.")

    canon_data, canon_affine = canonicalize_to_ras(np.asarray(data, dtype=np.float32), affine)
    return np.asarray(canon_data, dtype=np.float32), canon_affine, source_space


def mask_foreground_bbox_ras(mask: np.ndarray, affine: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Compute world RAS+ min/max bounding box of non-zero voxels."""
    idx = np.argwhere(mask > 0)
    pts_ras = nib.affines.apply_affine(affine, idx.astype(np.float64))
    return pts_ras.min(axis=0), pts_ras.max(axis=0)


def main() -> int:
    parser = argparse.ArgumentParser(description="MedRecon Week 1 offline coordinate verification spike.")
    parser.add_argument("--input", type=Path, default=None, help="Optional local .nrrd/.nii/.nii.gz file")
    parser.add_argument("--out-dir", type=Path, default=Path("data/spike_coords"))
    parser.add_argument("--download-dir", type=Path, default=Path("datasets/raw"))
    parser.add_argument("--hu-threshold", type=float, default=300.0)
    parser.add_argument("--max-faces", type=int, default=300_000)
    args = parser.parse_args()

    if args.input is not None:
        input_path = args.input.resolve()
        if not input_path.exists():
            print(f"[ERROR] Input file not found: {input_path}", file=sys.stderr)
            return 1
    else:
        input_path = download_ctchest(args.download_dir)

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    lower_name = input_path.name.lower()
    if lower_name.endswith(".nrrd"):
        raw_f32, ras_affine, source_space = load_nrrd_as_ras(input_path)
    elif lower_name.endswith(".nii") or lower_name.endswith(".nii.gz"):
        loaded_f32, loaded_aff = load_nifti_float32(input_path)
        canon_data, ras_affine = canonicalize_to_ras(loaded_f32, loaded_aff)
        raw_f32 = np.asarray(canon_data, dtype=np.float32)
        source_space = "nifti-canonicalized"
    else:
        print(f"[ERROR] Unsupported input extension: {input_path.name}", file=sys.stderr)
        return 1

    raw_path = out_dir / "raw.nii.gz"
    save_nifti_deterministic(raw_f32, ras_affine, raw_path, dtype=np.int16)

    raw_preview_path = out_dir / "raw.preview.nii.gz"
    prev_shape, prev_affine = generate_preview_nifti(raw_path, raw_preview_path, is_mask=False, max_dim=256)

    raw_loaded, raw_loaded_aff = load_nifti_float32(raw_path)
    bone_mask = (raw_loaded >= float(args.hu_threshold)).astype(np.uint8)
    bone_mask_path = out_dir / "bone_mask.nii.gz"
    save_nifti_deterministic(bone_mask, raw_loaded_aff, bone_mask_path, dtype=np.uint8)

    bone_mask_prev_path = out_dir / "bone_mask.preview.nii.gz"
    generate_preview_nifti(
        bone_mask_path,
        bone_mask_prev_path,
        target_grid=(prev_shape, prev_affine),
        is_mask=True,
        max_dim=256,
    )

    full_mesh = mask_to_mesh_ras(bone_mask, raw_loaded_aff)
    dec_mesh, mesh_metrics = decimate_mesh_safe(full_mesh, max_faces=args.max_faces)

    stl_path = out_dir / "bone_mesh.stl"
    export_stl_ras(dec_mesh, stl_path)

    # Quantitative verification
    spacing_mm = nib.affines.voxel_sizes(raw_loaded_aff)
    voxel_vol_mm3 = abs(float(np.linalg.det(raw_loaded_aff[:3, :3])))
    fg_voxels = int(np.count_nonzero(bone_mask))
    mask_volume_cm3 = fg_voxels * voxel_vol_mm3 / 1000.0

    raw_center = nib.affines.apply_affine(raw_loaded_aff, (np.array(raw_loaded.shape) - 1) / 2.0)
    prev_center = nib.affines.apply_affine(prev_affine, (np.array(prev_shape) - 1) / 2.0)
    preview_center_error_mm = float(np.linalg.norm(raw_center - prev_center))

    mask_min, mask_max = mask_foreground_bbox_ras(bone_mask, raw_loaded_aff)
    mesh_min, mesh_max = dec_mesh.bounds
    bbox_min_diff = float(np.max(np.abs(mask_min - mesh_min)))
    bbox_max_diff = float(np.max(np.abs(mask_max - mesh_max)))
    max_bbox_diff_mm = max(bbox_min_diff, bbox_max_diff)

    stl_header = stl_path.read_bytes()[:80]
    stl_header_ok = (stl_header == STL_RAS_HEADER) and (not stl_header.lower().startswith(b"solid"))

    hu_min = float(np.min(raw_loaded))
    hu_max = float(np.max(raw_loaded))
    hu_valid = bool(hu_min <= -500.0)

    report: dict[str, Any] = {
        "input_file": str(input_path),
        "input_sha256": compute_sha256(input_path),
        "source_space": source_space,
        "orientation_codes": "".join(nib.aff2axcodes(raw_loaded_aff)),
        "raw": {
            "shape": list(raw_loaded.shape),
            "spacing_mm": [round(float(x), 4) for x in spacing_mm],
            "affine_det": round(float(np.linalg.det(raw_loaded_aff[:3, :3])), 6),
            "hu_min": round(hu_min, 2),
            "hu_max": round(hu_max, 2),
            "hu_valid": hu_valid,
            "sha256": compute_sha256(raw_path),
            "size_bytes": raw_path.stat().st_size,
        },
        "preview": {
            "shape": list(prev_shape),
            "spacing_mm": [round(float(x), 4) for x in nib.affines.voxel_sizes(prev_affine)],
            "center_error_mm": round(preview_center_error_mm, 8),
            "size_bytes": raw_preview_path.stat().st_size,
        },
        "bone_mask": {
            "hu_threshold": float(args.hu_threshold),
            "foreground_voxels": fg_voxels,
            "volume_cm3": round(mask_volume_cm3, 4),
            "bbox_ras_min_mm": [round(float(x), 3) for x in mask_min],
            "bbox_ras_max_mm": [round(float(x), 3) for x in mask_max],
        },
        "bone_mesh": {
            **mesh_metrics,
            "bbox_ras_min_mm": [round(float(x), 3) for x in mesh_min],
            "bbox_ras_max_mm": [round(float(x), 3) for x in mesh_max],
            "bbox_max_deviation_mm": round(max_bbox_diff_mm, 4),
            "stl_header_ascii": stl_header.rstrip(b"\x00").decode("ascii", errors="replace"),
            "stl_header_ok": stl_header_ok,
            "stl_size_bytes": stl_path.stat().st_size,
        },
    }

    report_path = out_dir / "spike_report.json"
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    viewer_src = Path(__file__).resolve().parent / "spike_viewer.html"
    if viewer_src.exists():
        shutil.copy2(viewer_src, out_dir / "index.html")

    print("\n=== MedRecon Offline Coordinate Spike Report ===")
    print(json.dumps(report, indent=2, ensure_ascii=False))
    print(f"\nOutputs written to: {out_dir.resolve()}")
    print("Inspect in NiiVue : python -m http.server 8090 --directory data/spike_coords")
    print("Inspect in Slicer : drag raw.nii.gz, raw.preview.nii.gz, bone_mask.preview.nii.gz, bone_mesh.stl into 3D Slicer")

    if not stl_header_ok:
        print("[ERROR] Binary STL header check failed!", file=sys.stderr)
        return 2
    if preview_center_error_mm > 1e-3:
        print(f"[ERROR] Preview center error too large: {preview_center_error_mm} mm", file=sys.stderr)
        return 3
    if max_bbox_diff_mm > 2.0 * float(np.max(spacing_mm)):
        print(f"[ERROR] Mask vs mesh bounding box mismatch: {max_bbox_diff_mm} mm", file=sys.stderr)
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
