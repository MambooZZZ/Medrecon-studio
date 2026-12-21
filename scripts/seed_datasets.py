"""Idempotently seed public CT datasets (and optional GT masks) from datasets/manifest.yaml."""

from __future__ import annotations

import argparse
import shutil
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import nibabel as nib
import numpy as np
import yaml
from medrecon_engine.core.io import compute_sha256, save_nifti_deterministic, to_uint8_mask
from medrecon_engine.core.metrics import compute_artifact_metrics
from medrecon_engine.core.preview import compute_preview_grid, generate_preview_nifti
from medrecon_engine.core.types import ArtifactType
from medrecon_engine.deid import load_nifti_as_ras, load_nrrd_as_ras
from medrecon_engine.evaluation import compute_mask_bbox_ras
from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.storage import get_storage
from app.models.artifact import Artifact
from app.models.user import User
from app.models.volume import Volume
from app.services.volume_service import generate_volume_code
from app.workers.tasks_ingest import ingest_volume

REPO_ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = REPO_ROOT / "datasets" / "manifest.yaml"
RAW_DIR = REPO_ROOT / "datasets" / "raw"


def _ensure_local_file(entry: dict, *, filename_key: str = "filename", url_key: str = "url", sha_key: str = "sha256") -> Path | None:
    fname = str(entry.get(filename_key) or "").strip()
    if not fname:
        return None
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    target = RAW_DIR / fname
    expected_sha = str(entry.get(sha_key) or "").strip().lower()
    if target.exists():
        actual_sha = compute_sha256(target)
        if not expected_sha or actual_sha == expected_sha:
            print(f"[INFO] Using cached {target} (SHA-256 verified)")
            return target
        print(f"[WARN] SHA-256 mismatch for {target}, re-downloading...")
        target.unlink()

    url = str(entry.get(url_key) or "").strip()
    if not url:
        return None
    tmp = target.with_suffix(target.suffix + ".part")
    try:
        urllib.request.urlretrieve(url, str(tmp))
        if expected_sha and compute_sha256(tmp) != expected_sha:
            raise RuntimeError(f"Downloaded {fname} failed SHA-256 check")
        tmp.replace(target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return target


def _bind_local_gt_if_present(session_factory, storage, volume_id: uuid.UUID, gt_path: Path) -> None:
    with session_factory() as db:
        existing_gt = db.execute(
            select(Artifact).where(
                Artifact.volume_id == volume_id,
                Artifact.run_id.is_(None),
                Artifact.output_port == "gt",
            )
        ).scalar_one_or_none()
        if existing_gt is not None:
            print(f"[SKIP] GT mask already bound for volume={volume_id} artifact={existing_gt.id}")
            return
        vol = db.get(Volume, volume_id)
        if vol is None or vol.status != "READY" or not vol.spatial_meta:
            print(f"[WARN] Skipping GT bind for volume={volume_id}: not READY")
            return
        raw_shape = tuple(int(x) for x in vol.spatial_meta["shape"])
        raw_affine = np.asarray(vol.spatial_meta["affine_4x4"], dtype=np.float64)

    work_dir = storage.make_temp_work_dir("seed_gt_")
    try:
        if gt_path.name.lower().endswith(".nrrd"):
            ras_data, ras_affine, _space, _ = load_nrrd_as_ras(gt_path)
        else:
            ras_data, ras_affine, _space, _ = load_nifti_as_ras(gt_path)
        gt_mask = to_uint8_mask(ras_data)
        raw_min, raw_max = compute_mask_bbox_ras(raw_shape, raw_affine)
        gt_min, gt_max = compute_mask_bbox_ras(gt_mask.shape, ras_affine, mask=gt_mask)
        if not (np.all(raw_max >= gt_min) and np.all(gt_max >= raw_min)):
            raise RuntimeError(f"GT mask {gt_path.name} bounding box does not overlap volume {volume_id}")

        gt_local = work_dir / "gt.nii.gz"
        save_nifti_deterministic(gt_mask, ras_affine, gt_local, dtype=np.uint8)
        grid = compute_preview_grid(raw_shape, raw_affine, max_dim=256)
        gt_prev = work_dir / "gt.preview.nii.gz"
        generate_preview_nifti(gt_local, gt_prev, target_grid=grid, is_mask=True, max_dim=256)

        art_id = uuid.uuid4()
        gt_key = storage.put_file_atomic(gt_local, f"volumes/{volume_id}/gt_{art_id.hex[:8]}.nii.gz")
        prev_key = storage.put_file_atomic(gt_prev, f"volumes/{volume_id}/gt_{art_id.hex[:8]}.preview.nii.gz")
        metrics = compute_artifact_metrics(ArtifactType.MASK_LABEL, gt_local)
        metrics["orientation_codes"] = "".join(nib.aff2axcodes(ras_affine))

        with session_factory() as db:
            db.add(
                Artifact(
                    id=art_id,
                    volume_id=volume_id,
                    run_id=None,
                    source_node_execution_id=None,
                    output_port="gt",
                    artifact_type="MASK_LABEL",
                    storage_key=gt_key,
                    preview_storage_key=prev_key,
                    sha256=compute_sha256(gt_local),
                    size_bytes=gt_local.stat().st_size,
                    artifact_metadata=metrics,
                )
            )
            db.commit()
        print(f"[OK] Bound GT mask '{gt_path.name}' -> artifact={art_id} labels={metrics.get('labels')}")
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def seed_datasets(timeout_s: int = 180, dataset_filter: str | None = None) -> int:
    settings = get_settings()
    storage = get_storage()
    session_factory = get_session_factory()

    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    all_entries = manifest.get("datasets", [])
    if dataset_filter:
        entries = [item for item in all_entries if str(item.get("id")) == dataset_filter]
        if not entries:
            raise RuntimeError(f"Dataset id '{dataset_filter}' not found in manifest.yaml")
    else:
        entries = [item for item in all_entries if item.get("seed_default")]

    if not entries:
        print("[INFO] No matching datasets configured in manifest.yaml")
        return 0

    with session_factory() as db:
        admin = db.execute(
            select(User).where(User.username == settings.init_admin_username)
        ).scalar_one_or_none()
        admin_id = admin.id if admin else None

    for entry in entries:
        dataset_id = str(entry["id"])
        volume_id: uuid.UUID | None = None
        with session_factory() as db:
            existing = db.execute(
                select(Volume).where(
                    Volume.dataset_source == dataset_id,
                    Volume.deleted_at.is_(None),
                )
            ).scalar_one_or_none()
            if existing is not None:
                raw_art = db.execute(
                    select(Artifact).where(
                        Artifact.volume_id == existing.id,
                        Artifact.run_id.is_(None),
                        Artifact.output_port == "raw",
                    )
                ).scalar_one_or_none()
                print(
                    f"[SKIP] Dataset '{dataset_id}' already seeded as volume={existing.id} "
                    f"code={existing.code} status={existing.status} raw_artifact={raw_art.id if raw_art else None}"
                )
                volume_id = existing.id

        if volume_id is None:
            local_src = _ensure_local_file(entry)
            if local_src is None:
                raise RuntimeError(
                    f"Dataset '{dataset_id}' missing local file datasets/raw/{entry.get('filename')} and direct url"
                )
            src_sha = compute_sha256(local_src)
            upload_id = uuid.uuid4().hex
            q_dir_key, q_dir_abs = storage.make_quarantine_dir(upload_id)
            q_file_key = f"{q_dir_key}/{entry['filename']}"
            shutil.copy2(local_src, q_dir_abs / entry["filename"])

            with session_factory() as db:
                volume = Volume(
                    id=uuid.uuid4(),
                    code=generate_volume_code(src_sha, settings.deid_salt),
                    modality=str(entry.get("modality", "CT")),
                    source_format=str(entry["format"]).upper(),
                    dataset_source=dataset_id,
                    status="INGESTING",
                    created_by=admin_id,
                )
                db.add(volume)
                db.commit()
                volume_id = volume.id
                volume_code = volume.code

            print(f"[INFO] Dispatching ingest_volume for '{dataset_id}' (volume={volume_id}, code={volume_code})...")
            ingest_volume.apply_async(
                args=[str(volume_id), q_file_key, q_dir_key],
                queue="q_compute",
                task_id=f"ingest-{volume_id}",
            )

            deadline = time.monotonic() + timeout_s
            while time.monotonic() < deadline:
                with session_factory() as db:
                    vol = db.get(Volume, volume_id)
                    if vol is None:
                        raise RuntimeError(f"Volume {volume_id} disappeared during ingest")
                    if vol.status == "READY":
                        art = db.execute(
                            select(Artifact).where(
                                Artifact.volume_id == vol.id,
                                Artifact.run_id.is_(None),
                                Artifact.output_port == "raw",
                            )
                        ).scalar_one()
                        print(
                            f"[OK] Seeded '{dataset_id}' -> READY | volume={vol.id} | code={vol.code} | "
                            f"raw_artifact={art.id} | shape={vol.spatial_meta.get('shape')} | "
                            f"hu_valid={vol.spatial_meta.get('hu_valid')}"
                        )
                        break
                    if vol.status == "FAILED":
                        raise RuntimeError(f"Dataset '{dataset_id}' ingestion failed: {vol.error_message}")
                time.sleep(1.0)
            else:
                raise TimeoutError(f"Timed out waiting for dataset '{dataset_id}' ingestion ({timeout_s}s)")

        # Bind optional GT mask if configured and present locally (e.g. coronacases_001_lung_mask.nii.gz)
        gt_src = _ensure_local_file(entry, filename_key="gt_filename", url_key="gt_url", sha_key="gt_sha256")
        if gt_src is not None and volume_id is not None:
            _bind_local_gt_if_present(session_factory, storage, volume_id, gt_src)

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed public CT datasets (with optional GT mask)")
    parser.add_argument("--dataset", default=None, help="Specific dataset id from manifest.yaml")
    parser.add_argument("--timeout", type=int, default=180, help="Ingest wait timeout in seconds")
    args = parser.parse_args()
    return seed_datasets(timeout_s=args.timeout, dataset_filter=args.dataset)


if __name__ == "__main__":
    sys.exit(main())
