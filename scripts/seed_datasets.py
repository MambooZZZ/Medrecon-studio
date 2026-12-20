"""Idempotently seed default public CT datasets from datasets/manifest.yaml via q_compute."""

from __future__ import annotations

import shutil
import sys
import time
import urllib.request
import uuid
from pathlib import Path

import yaml
from medrecon_engine.core.io import compute_sha256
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


def _ensure_local_file(entry: dict) -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    target = RAW_DIR / entry["filename"]
    expected_sha = str(entry.get("sha256") or "").strip().lower()
    if target.exists():
        actual_sha = compute_sha256(target)
        if not expected_sha or actual_sha == expected_sha:
            print(f"[INFO] Using cached {target} (SHA-256 verified)")
            return target
        print(f"[WARN] SHA-256 mismatch for {target}, re-downloading...")
        target.unlink()

    url = str(entry.get("url") or "").strip()
    if not url:
        raise RuntimeError(f"Dataset '{entry['id']}' missing local file and download url")
    tmp = target.with_suffix(target.suffix + ".part")
    try:
        urllib.request.urlretrieve(url, str(tmp))
        if expected_sha and compute_sha256(tmp) != expected_sha:
            raise RuntimeError(f"Downloaded {entry['filename']} failed SHA-256 check")
        tmp.replace(target)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return target


def seed_datasets(timeout_s: int = 180) -> int:
    settings = get_settings()
    storage = get_storage()
    session_factory = get_session_factory()

    manifest = yaml.safe_load(MANIFEST_PATH.read_text(encoding="utf-8"))
    entries = [item for item in manifest.get("datasets", []) if item.get("seed_default")]
    if not entries:
        print("[INFO] No seed_default datasets configured in manifest.yaml")
        return 0

    with session_factory() as db:
        admin = db.execute(
            select(User).where(User.username == settings.init_admin_username)
        ).scalar_one_or_none()
        admin_id = admin.id if admin else None

    for entry in entries:
        dataset_id = str(entry["id"])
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
                continue

        local_src = _ensure_local_file(entry)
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

    return 0


if __name__ == "__main__":
    sys.exit(seed_datasets())
