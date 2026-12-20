"""Integration tests for volume upload, async ingestion, preview auth, and soft delete."""

from __future__ import annotations

import uuid
from pathlib import Path
from unittest.mock import patch

import nibabel as nib
import nrrd
import numpy as np
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password
from app.core.storage import LocalVolumeStorage
from app.models.artifact import Artifact
from app.models.pipeline import PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.workers.tasks_ingest import run_ingest_volume


def _auth_header(client: TestClient, db: Session, username: str, role: str) -> tuple[dict[str, str], User]:
    user = User(username=username, password_hash=hash_password("Pass12345!"), role=role, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": "Pass12345!"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}, user


def _make_nrrd_file(path: Path) -> bytes:
    data = np.full((24, 24, 12), -1000, dtype=np.int16)
    data[6:18, 6:18, 3:9] = 400
    header = {
        "space": "left-posterior-superior",
        "space directions": np.array([[1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [0.0, 0.0, 2.0]]),
        "space origin": np.array([0.0, 0.0, 0.0]),
        "custom_phi": "SHOULD_NOT_APPEAR",
    }
    nrrd.write(str(path), data, header)
    return path.read_bytes()


def _make_fake_hu_nifti(path: Path) -> bytes:
    data = np.linspace(0, 255, 20 * 20 * 10, dtype=np.float32).reshape((20, 20, 10))
    nib.save(nib.Nifti1Image(data, np.eye(4)), str(path))
    return path.read_bytes()


def test_upload_unsupported_format_and_size_limit(
    client: TestClient, db_session: Session, monkeypatch
) -> None:
    headers, _ = _auth_header(client, db_session, "res_u1", "RESEARCHER")

    bad = client.post(
        "/api/v1/volumes",
        headers=headers,
        files={"file": ("dicom.zip", b"PK\x03\x04", "application/zip")},
    )
    assert bad.status_code == 400
    assert bad.json()["code"] == "UNSUPPORTED_FORMAT"

    monkeypatch.setenv("MAX_UPLOAD_BYTES", "16")
    get_settings.cache_clear()
    too_big = client.post(
        "/api/v1/volumes",
        headers=headers,
        files={"file": ("big.nii.gz", b"x" * 64, "application/gzip")},
    )
    assert too_big.status_code == 413
    assert too_big.json()["code"] == "VOLUME_TOO_LARGE"


def test_upload_and_ingest_nrrd_success_and_quarantine_cleaned(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    tmp_path: Path,
) -> None:
    headers, _ = _auth_header(client, db_session, "res_ok", "RESEARCHER")
    payload = _make_nrrd_file(tmp_path / "chest.nrrd")

    dispatched: list[tuple[str, str, str]] = []

    def _capture_apply_async(args, **_kwargs):
        dispatched.append((args[0], args[1], args[2]))

    with patch("app.workers.tasks_ingest.ingest_volume.apply_async", side_effect=_capture_apply_async):
        resp = client.post(
            "/api/v1/volumes",
            headers=headers,
            files={"file": ("chest.nrrd", payload, "application/octet-stream")},
        )
    assert resp.status_code == 202, resp.text
    vol_id = resp.json()["id"]
    assert resp.json()["status"] == "INGESTING"
    assert len(dispatched) == 1

    # Run ingestion task synchronously against test DB + test storage.
    run_ingest_volume(*dispatched[0])

    # Quarantine must be completely cleaned up.
    q_dir = test_storage.resolve_path(dispatched[0][2])
    assert not q_dir.exists()

    detail = client.get(f"/api/v1/volumes/{vol_id}", headers=headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "READY"
    assert body["spatial_meta"]["hu_valid"] is True
    assert body["spatial_meta"]["orientation_codes"] == "RAS"
    assert "SHOULD_NOT_APPEAR" not in str(body["deid_report"])
    raw_artifact_id = body["raw_artifact_id"]
    assert raw_artifact_id is not None

    # Unauthenticated preview download must be rejected; Bearer download succeeds.
    assert client.get(f"/api/v1/artifacts/{raw_artifact_id}/preview").status_code == 401
    prev_resp = client.get(f"/api/v1/artifacts/{raw_artifact_id}/preview", headers=headers)
    assert prev_resp.status_code == 200
    assert len(prev_resp.content) > 0

    file_resp = client.get(f"/api/v1/artifacts/{raw_artifact_id}/file", headers=headers)
    assert file_resp.status_code == 200
    assert len(file_resp.content) > 0


def test_ingest_fake_hu_warning_and_failure_cleans_quarantine(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    tmp_path: Path,
) -> None:
    headers, _ = _auth_header(client, db_session, "res_hu", "RESEARCHER")
    fake_payload = _make_fake_hu_nifti(tmp_path / "fake.nii.gz")

    dispatched: list[tuple[str, str, str]] = []
    with patch(
        "app.workers.tasks_ingest.ingest_volume.apply_async",
        side_effect=lambda args, **_: dispatched.append(tuple(args)),
    ):
        resp = client.post(
            "/api/v1/volumes",
            headers=headers,
            files={"file": ("fake.nii.gz", fake_payload, "application/gzip")},
        )
    assert resp.status_code == 202
    vol_id = resp.json()["id"]
    run_ingest_volume(*dispatched[0])

    detail = client.get(f"/api/v1/volumes/{vol_id}", headers=headers).json()
    assert detail["status"] == "READY"
    assert detail["spatial_meta"]["hu_valid"] is False
    assert detail["deid_report"]["warnings"]

    # Corrupt file triggers FAILED and still removes quarantine dir.
    dispatched.clear()
    with patch(
        "app.workers.tasks_ingest.ingest_volume.apply_async",
        side_effect=lambda args, **_: dispatched.append(tuple(args)),
    ):
        bad_resp = client.post(
            "/api/v1/volumes",
            headers=headers,
            files={"file": ("corrupt.nrrd", b"not-a-valid-nrrd", "application/octet-stream")},
        )
    assert bad_resp.status_code == 202
    bad_vol_id = bad_resp.json()["id"]
    run_ingest_volume(*dispatched[0])
    assert not test_storage.resolve_path(dispatched[0][2]).exists()
    bad_detail = client.get(f"/api/v1/volumes/{bad_vol_id}", headers=headers).json()
    assert bad_detail["status"] == "FAILED"
    assert bad_detail["error_message"]


def test_soft_delete_blocks_when_active_run_exists(client: TestClient, db_session: Session) -> None:
    headers, user = _auth_header(client, db_session, "res_del", "RESEARCHER")
    vol = Volume(
        id=uuid.uuid4(),
        code="CT-TESTDEL-01",
        modality="CT",
        source_format="NRRD",
        dataset_source="upload",
        status="READY",
        created_by=user.id,
    )
    db_session.add(vol)
    db_session.commit()

    run = PipelineRun(
        id=uuid.uuid4(),
        volume_id=vol.id,
        status="RUNNING",
        dag_snapshot={"nodes": [], "edges": []},
        progress=0.0,
        triggered_by=user.id,
    )
    db_session.add(run)
    db_session.commit()

    blocked = client.delete(f"/api/v1/volumes/{vol.id}", headers=headers)
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "VOLUME_HAS_ACTIVE_RUNS"

    run.status = "SUCCEEDED"
    db_session.commit()

    ok = client.delete(f"/api/v1/volumes/{vol.id}", headers=headers)
    assert ok.status_code == 204
    assert client.get(f"/api/v1/volumes/{vol.id}", headers=headers).status_code == 404
    assert db_session.execute(select(Volume).where(Volume.id == vol.id)).scalar_one().deleted_at is not None
