"""Reproducible 3D GT quantitative benchmark runner for MedRecon Studio (Positioning A).

Runs the offline ``ct_lung_recon`` preset (or custom HU window override) on a real CT
volume (e.g. COVID-19-CT-Seg ``coronacases_001``) and evaluates the predicted lung mask
against the expert Ground Truth ``Lung_Mask`` in RAS+ physical coordinates using
``medrecon_engine`` without modifying any engine code.
"""

from __future__ import annotations

import argparse
import copy
import json
import shutil
import sys
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import nibabel as nib
import numpy as np
import yaml
from medrecon_engine.cli import run_dag_offline
from medrecon_engine.core.io import compute_sha256, save_nifti_deterministic, to_uint8_mask
from medrecon_engine.deid import load_nifti_as_ras, load_nrrd_as_ras
from medrecon_engine.evaluation import compute_mask_bbox_ras, evaluate_masks
from medrecon_engine.presets import get_preset_dag

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / "datasets" / "manifest.yaml"
RAW_DIR = REPO_ROOT / "datasets" / "raw"
DEFAULT_BENCH_DIR = REPO_ROOT / "data" / "benchmarks"


def _load_manifest_entry(dataset_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    for entry in manifest.get("datasets", []):
        if str(entry.get("id")) == dataset_id:
            return manifest, entry
    raise RuntimeError(f"Dataset '{dataset_id}' not found in {MANIFEST_PATH}")


def _write_manifest_hashes(
    dataset_id: str,
    ct_sha: str,
    gt_sha: str,
    *,
    ct_url: str | None = None,
    gt_url: str | None = None,
) -> None:
    manifest, entry = _load_manifest_entry(dataset_id)
    entry["sha256"] = ct_sha
    entry["gt_sha256"] = gt_sha
    if ct_url:
        entry["url"] = ct_url
    if gt_url:
        entry["gt_url"] = gt_url
    MANIFEST_PATH.write_text(
        yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    print(f"[OK] Updated {MANIFEST_PATH} for '{dataset_id}' (sha256 & gt_sha256)")


def _prepare_ras_input(src_path: Path, dst_path: Path, *, is_mask: bool) -> dict[str, Any]:
    if src_path.name.lower().endswith(".nrrd"):
        data, affine, orig_space, extra = load_nrrd_as_ras(src_path)
    else:
        data, affine, orig_space, extra = load_nifti_as_ras(src_path)

    if is_mask:
        arr = to_uint8_mask(data)
        save_nifti_deterministic(arr, affine, dst_path, dtype=np.uint8)
        labels = sorted(int(v) for v in np.unique(arr) if int(v) > 0)
        return {
            "shape": [int(x) for x in arr.shape],
            "spacing_mm": [round(float(x), 4) for x in nib.affines.voxel_sizes(affine)],
            "orientation_codes": "".join(nib.aff2axcodes(affine)),
            "original_space": orig_space,
            "labels": labels,
        }

    arr = np.asarray(data, dtype=np.float32)
    arr = np.nan_to_num(arr, nan=-1024.0, posinf=3071.0, neginf=-1024.0)
    arr = np.clip(np.rint(arr), -32768, 32767).astype(np.int16)
    save_nifti_deterministic(arr, affine, dst_path, dtype=np.int16)
    return {
        "shape": [int(x) for x in arr.shape],
        "spacing_mm": [round(float(x), 4) for x in nib.affines.voxel_sizes(affine)],
        "orientation_codes": "".join(nib.aff2axcodes(affine)),
        "original_space": orig_space,
        "hu_min": int(arr.min()),
        "hu_max": int(arr.max()),
        "extra": extra,
    }


def _build_dag(
    preset_key: str,
    *,
    hu_low: float | None = None,
    hu_high: float | None = None,
) -> dict[str, Any]:
    dag = copy.deepcopy(get_preset_dag(preset_key))
    for node in dag.get("nodes", []):
        if node.get("operator_id") == "segment.threshold_hu":
            params = node.setdefault("params", {})
            if hu_low is not None:
                params["low_hu"] = float(hu_low)
            if hu_high is not None:
                params["high_hu"] = float(hu_high)
    return dag


def _find_final_mask_and_mesh(report: dict[str, Any]) -> tuple[Path, dict[str, Any] | None]:
    last_mask: Path | None = None
    last_mesh_metrics: dict[str, Any] | None = None
    for node in report.get("nodes", []):
        outputs = node.get("outputs", {})
        for _port, info in outputs.items():
            atype = info.get("artifact_type")
            if atype == "MASK_LABEL":
                last_mask = Path(info["path"])
            elif atype == "MESH_STL":
                last_mesh_metrics = info.get("metrics")
    if last_mask is None or not last_mask.is_file():
        raise RuntimeError("No MASK_LABEL output produced by pipeline")
    return last_mask, last_mesh_metrics


def run_benchmark(
    *,
    ct_path: Path,
    gt_path: Path,
    dataset_id: str,
    preset_key: str = "ct_lung_recon",
    hu_low: float | None = None,
    hu_high: float | None = None,
    out_dir: Path | None = None,
    write_manifest: bool = False,
) -> dict[str, Any]:
    ct_path = ct_path.resolve()
    gt_path = gt_path.resolve()
    if not ct_path.is_file():
        raise FileNotFoundError(f"CT volume not found: {ct_path}")
    if not gt_path.is_file():
        raise FileNotFoundError(f"GT mask not found: {gt_path}")

    ct_sha = compute_sha256(ct_path)
    gt_sha = compute_sha256(gt_path)
    print(f"[INFO] CT  : {ct_path.name} ({ct_path.stat().st_size / (1024 * 1024):.2f} MiB) sha256={ct_sha}")
    print(f"[INFO] GT  : {gt_path.name} ({gt_path.stat().st_size / (1024 * 1024):.2f} MiB) sha256={gt_sha}")

    if write_manifest:
        _write_manifest_hashes(dataset_id, ct_sha, gt_sha)

    target_dir = (out_dir or (DEFAULT_BENCH_DIR / dataset_id)).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    work_dir = Path(tempfile.mkdtemp(prefix="medrecon_bench_"))
    try:
        ct_ras = work_dir / "ct_ras.nii.gz"
        gt_ras = work_dir / "gt_ras.nii.gz"
        ct_meta = _prepare_ras_input(ct_path, ct_ras, is_mask=False)
        gt_meta = _prepare_ras_input(gt_path, gt_ras, is_mask=True)

        # Verify physical RAS+ bounding-box overlap before running reconstruction
        ct_img = nib.load(str(ct_ras))
        gt_img = nib.load(str(gt_ras))
        ct_min, ct_max = compute_mask_bbox_ras(ct_img.shape[:3], ct_img.affine)
        gt_min, gt_max = compute_mask_bbox_ras(gt_img.shape[:3], gt_img.affine)
        if not (np.all(ct_max >= gt_min) and np.all(gt_max >= ct_min)):
            raise RuntimeError("CT and GT mask physical RAS+ bounding boxes do not overlap")

        dag = _build_dag(preset_key, hu_low=hu_low, hu_high=hu_high)
        dag_path = work_dir / "dag.json"
        dag_path.write_text(json.dumps(dag, ensure_ascii=False, indent=2), encoding="utf-8")

        t0 = time.perf_counter()
        cli_report = run_dag_offline(dag_path, ct_ras, work_dir / "run_out")
        elapsed_s = round(time.perf_counter() - t0, 2)

        pred_mask_path, mesh_metrics = _find_final_mask_and_mesh(cli_report)
        eval_combined = evaluate_masks(gt_ras, pred_mask_path)

        per_label: dict[str, dict[str, Any]] = {}
        for lbl in gt_meta["labels"]:
            per_label[str(lbl)] = evaluate_masks(
                gt_ras,
                pred_mask_path,
                baseline_labels=[lbl],
            )

        summary = {
            "generated_at": datetime.now(UTC).isoformat(),
            "dataset_id": dataset_id,
            "preset_key": preset_key,
            "hu_override": {"low_hu": hu_low, "high_hu": hu_high},
            "ct": {
                "filename": ct_path.name,
                "size_bytes": ct_path.stat().st_size,
                "sha256": ct_sha,
                **ct_meta,
            },
            "gt": {
                "filename": gt_path.name,
                "size_bytes": gt_path.stat().st_size,
                "sha256": gt_sha,
                **gt_meta,
            },
            "pipeline_elapsed_s": elapsed_s,
            "evaluation_combined": eval_combined,
            "evaluation_per_gt_label": per_label,
            "mesh_metrics": mesh_metrics,
            "node_timings_ms": [
                {
                    "node_id": n["node_id"],
                    "operator_id": n["operator_id"],
                    "duration_ms": n["duration_ms"],
                }
                for n in cli_report.get("nodes", [])
            ],
        }

        report_json = target_dir / f"{dataset_id}_benchmark.json"
        report_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

        print("\n=== MedRecon 3D GT Benchmark Summary ===")
        print(f"Dataset          : {dataset_id} ({preset_key})")
        print(f"CT Shape/Spacing : {ct_meta['shape']} / {ct_meta['spacing_mm']} mm ({ct_meta['orientation_codes']})")
        print(f"Elapsed          : {elapsed_s} s")
        print(f"3D Dice (all>0)  : {eval_combined['dice']:.4f}")
        print(f"3D IoU  (all>0)  : {eval_combined['iou']:.4f}")
        print(
            f"Volume (GT/Pred) : {eval_combined['baseline_volume_cm3']:.2f} cm³ / "
            f"{eval_combined['candidate_volume_cm3']:.2f} cm³ "
            f"(diff {eval_combined['volume_diff_cm3']:+.2f} cm³, {eval_combined['volume_rel_diff_pct']}%)"
        )
        if mesh_metrics:
            print(
                f"Mesh STL         : faces={mesh_metrics.get('face_count')} | "
                f"watertight={mesh_metrics.get('is_watertight')} | "
                f"area={mesh_metrics.get('surface_area_cm2')} cm²"
            )
        print(f"Report saved     : {report_json}")
        return summary
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run reproducible 3D CT GT Dice/IoU benchmark")
    parser.add_argument("--dataset", default="coronacases_001", help="Dataset id in datasets/manifest.yaml")
    parser.add_argument("--ct", type=Path, default=None, help="Explicit local path to CT NIfTI/NRRD")
    parser.add_argument("--gt", type=Path, default=None, help="Explicit local path to GT mask NIfTI/NRRD")
    parser.add_argument(
        "--preset",
        default="ct_lung_recon",
        choices=["ct_lung_recon", "ct_bone_recon"],
        help="Built-in reconstruction preset",
    )
    parser.add_argument("--hu-low", type=float, default=None, help="Optional override for segment.threshold_hu low_hu")
    parser.add_argument("--hu-high", type=float, default=None, help="Optional override for segment.threshold_hu high_hu")
    parser.add_argument("--out-dir", type=Path, default=None, help="Output directory for JSON report")
    parser.add_argument(
        "--write-manifest",
        action="store_true",
        help="Write computed CT/GT SHA-256 back to datasets/manifest.yaml",
    )
    args = parser.parse_args(argv)

    ct_path = args.ct
    gt_path = args.gt
    if ct_path is None or gt_path is None:
        _, entry = _load_manifest_entry(args.dataset)
        if ct_path is None:
            ct_path = RAW_DIR / str(entry["filename"])
        if gt_path is None:
            gt_path = RAW_DIR / str(entry["gt_filename"])

    run_benchmark(
        ct_path=ct_path,
        gt_path=gt_path,
        dataset_id=args.dataset,
        preset_key=args.preset,
        hu_low=args.hu_low,
        hu_high=args.hu_high,
        out_dir=args.out_dir,
        write_manifest=args.write_manifest,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
