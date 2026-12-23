"""Phase 4a integration tests (TC-C01 ~ TC-C06) against real PostgreSQL + Redis."""

from __future__ import annotations

import base64
import sys
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pydicom
from fastapi.testclient import TestClient
from medrecon_engine.core.io import compute_sha256, save_nifti_deterministic
from medrecon_engine.presets import get_preset_dag
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.security import hash_password
from app.core.storage import LocalVolumeStorage
from app.models.artifact import Artifact
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.services.orchestrator import advance_run_and_dispatch
from app.workers.tasks_compute import run_execute_node
from app.workers.tasks_eval import execute_evaluation_comparison
from app.workers.tasks_ingest import run_ingest_volume

_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from make_mock_phi_dicom import MOCK_PHI_MARKERS, build_mock_phi_dicom_zip  # noqa: E402

# Minimal valid 1x1 PNG bytes
_TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)


def _create_user_and_headers(
    client: TestClient, db: Session, username: str, role: str, password: str = "Pass12345!"
) -> tuple[dict[str, str], User]:
    user = User(username=username, password_hash=hash_password(password), role=role, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}, user


def _seed_ready_volume(
    db: Session,
    storage: LocalVolumeStorage,
    owner: User,
) -> tuple[Volume, Artifact]:
    arr = np.full((32, 32, 24), -1000.0, dtype=np.float32)
    arr[4:28, 4:28, 3:21] = 40.0
    arr[10:22, 10:22, 6:18] = 600.0
    vol_id = uuid.uuid4()
    tmp_raw = storage.make_temp_work_dir("p4a_") / "raw.nii.gz"
    affine = np.eye(4, dtype=np.float64)
    save_nifti_deterministic(arr, affine, tmp_raw, dtype=np.int16)
    sha = compute_sha256(tmp_raw)
    size = tmp_raw.stat().st_size
    raw_key = storage.put_file_atomic(tmp_raw, f"volumes/{vol_id}/raw.nii.gz")

    vol = Volume(
        id=vol_id,
        code=f"CT-P4A-{vol_id.hex[:6].upper()}",
        modality="CT",
        source_format="NIFTI",
        dataset_source="test",
        status="READY",
        spatial_meta={
            "shape": [32, 32, 24],
            "spacing_mm": [1.0, 1.0, 1.0],
            "affine_4x4": affine.tolist(),
            "orientation_codes": "RAS",
            "hu_min": -1000.0,
            "hu_max": 600.0,
            "hu_valid": True,
        },
        created_by=owner.id,
    )
    db.add(vol)
    db.flush()
    art = Artifact(
        volume_id=vol.id,
        run_id=None,
        source_node_execution_id=None,
        output_port="raw",
        artifact_type="CT_VOLUME_HU",
        storage_key=raw_key,
        preview_storage_key=None,
        sha256=sha,
        size_bytes=size,
        artifact_metadata={"shape": [32, 32, 24]},
    )
    db.add(art)
    db.commit()
    db.refresh(vol)
    db.refresh(art)
    return vol, art


def _drive_run_sync(run_id: uuid.UUID, sf: sessionmaker[Session], storage: LocalVolumeStorage) -> None:
    for _ in range(30):
        advance_run_and_dispatch(run_id, session_factory=sf, storage=storage, dispatch_fn=lambda _: None)
        with sf() as db:
            queued = list(
                db.execute(
                    select(NodeExecution.id).where(
                        NodeExecution.run_id == run_id, NodeExecution.status == "QUEUED"
                    )
                )
                .scalars()
                .all()
            )
            st = db.execute(select(PipelineRun.status).where(PipelineRun.id == run_id)).scalar_one()
        if st in ("SUCCEEDED", "FAILED", "CANCELLED"):
            return
        for qid in queued:
            run_execute_node(str(qid), session_factory=sf, storage=storage, enqueue_advance=False)
    raise AssertionError(f"Run {run_id} did not finish")


def test_tc_c01_cooperative_cancel_queued_and_running(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    res_headers, res_user = _create_user_and_headers(client, db_session, "p4a_cancel_res", "RESEARCHER")
    rev_headers, _ = _create_user_and_headers(client, db_session, "p4a_cancel_rev", "REVIEWER")
    vol, _ = _seed_ready_volume(db_session, test_storage, res_user)
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # 1) REVIEWER cannot cancel
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post(
            "/api/v1/runs",
            headers=res_headers,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    r1_id = uuid.UUID(r1.json()["id"])
    assert client.post(f"/api/v1/runs/{r1_id}/cancel", headers=rev_headers).status_code == 403

    # 2) Cancel with NO active RUNNING node -> straight to CANCELLED
    advance_run_and_dispatch(r1_id, session_factory=sf, storage=test_storage, dispatch_fn=lambda _: None)
    c1 = client.post(f"/api/v1/runs/{r1_id}/cancel", headers=res_headers)
    assert c1.status_code == 200, c1.text
    assert c1.json()["status"] == "CANCELLED"
    d1 = client.get(f"/api/v1/runs/{r1_id}", headers=res_headers).json()
    by_id1 = {n["node_id"]: n for n in d1["nodes"]}
    assert by_id1["denoise_1"]["status"] == "CANCELLED"
    assert by_id1["export_1"]["status"] == "SKIPPED"

    # 3) Cancel while denoise_1 is RUNNING -> CANCELLING -> worker discards/cancels -> CANCELLED
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r2 = client.post(
            "/api/v1/runs",
            headers=res_headers,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    r2_id = uuid.UUID(r2.json()["id"])
    advance_run_and_dispatch(r2_id, session_factory=sf, storage=test_storage, dispatch_fn=lambda _: None)
    with sf() as db:
        denoise = db.execute(
            select(NodeExecution).where(
                NodeExecution.run_id == r2_id, NodeExecution.node_id == "denoise_1"
            )
        ).scalar_one()
        denoise_id = denoise.id

    def _cancel_mid_flight() -> None:
        with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
            resp = client.post(f"/api/v1/runs/{r2_id}/cancel", headers=res_headers)
        assert resp.status_code == 200
        assert resp.json()["status"] == "CANCELLING"
        advance_run_and_dispatch(r2_id, session_factory=sf, storage=test_storage, dispatch_fn=lambda _: None)

    outcome = run_execute_node(
        str(denoise_id),
        session_factory=sf,
        storage=test_storage,
        after_finish_hook=_cancel_mid_flight,
        enqueue_advance=False,
    )
    assert outcome == "CANCELLED"
    advance_run_and_dispatch(r2_id, session_factory=sf, storage=test_storage, dispatch_fn=lambda _: None)
    d2 = client.get(f"/api/v1/runs/{r2_id}", headers=res_headers).json()
    assert d2["status"] == "CANCELLED"
    assert d2["progress"] == 1.0
    by_id2 = {n["node_id"]: n for n in d2["nodes"]}
    assert by_id2["denoise_1"]["status"] == "CANCELLED"
    assert by_id2["export_1"]["status"] == "SKIPPED"


def test_tc_c02_rerun_cache_hit_and_lineage(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    headers, user = _create_user_and_headers(client, db_session, "p4a_rerun", "RESEARCHER")
    vol, _ = _seed_ready_volume(db_session, test_storage, user)
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post(
            "/api/v1/runs",
            headers=headers,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    r1_id = uuid.UUID(r1.json()["id"])
    _drive_run_sync(r1_id, sf, test_storage)

    # Terminal run cannot be cancelled
    bad_cancel = client.post(f"/api/v1/runs/{r1_id}/cancel", headers=headers)
    assert bad_cancel.status_code == 409
    assert bad_cancel.json()["code"] == "RUN_ALREADY_TERMINAL"

    # Rerun clones dag_snapshot, sets parent_run_id, and hits 100% cache (0 ms)
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r2 = client.post(f"/api/v1/runs/{r1_id}/rerun", headers=headers)
    assert r2.status_code == 202, r2.text
    assert r2.json()["parent_run_id"] == str(r1_id)
    r2_id = uuid.UUID(r2.json()["id"])
    _drive_run_sync(r2_id, sf, test_storage)

    d2 = client.get(f"/api/v1/runs/{r2_id}", headers=headers).json()
    assert d2["status"] == "SUCCEEDED"
    assert all(n["cache_hit"] is True and n["metrics"]["duration_ms"] == 0 for n in d2["nodes"])

    lineage = client.get(f"/api/v1/runs/{r2_id}/lineage", headers=headers)
    assert lineage.status_code == 200, lineage.text
    body = lineage.json()
    assert body["parent_run_id"] == str(r1_id)
    raw_nodes = [n for n in body["nodes"] if n["kind"] == "volume_raw"]
    assert len(raw_nodes) == 1
    op_nodes = [n for n in body["nodes"] if n["kind"] == "operator_node"]
    assert len(op_nodes) == 9
    assert all(n["cache_source_run_id"] == str(r1_id) for n in op_nodes)


def test_tc_c03_gt_binding_protection_and_evaluation(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
    tmp_path: Path,
) -> None:
    headers, user = _create_user_and_headers(client, db_session, "p4a_eval", "RESEARCHER")
    vol, _ = _seed_ready_volume(db_session, test_storage, user)
    vol2, _ = _seed_ready_volume(db_session, test_storage, user)
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # 1) Non-overlapping GT must fail 400 and leave volume READY
    far_mask = np.zeros((16, 16, 16), dtype=np.uint8)
    far_mask[4:10, 4:10, 4:10] = 1
    far_aff = np.eye(4)
    far_aff[:3, 3] = [500.0, 500.0, 500.0]
    far_path = save_nifti_deterministic(far_mask, far_aff, tmp_path / "far.nii.gz", dtype=np.uint8)
    bad_gt = client.post(
        f"/api/v1/volumes/{vol.id}/ground-truth",
        headers=headers,
        files={"file": ("far.nii.gz", far_path.read_bytes(), "application/gzip")},
    )
    assert bad_gt.status_code == 400
    assert bad_gt.json()["code"] == "GT_BBOX_NO_OVERLAP"
    assert client.get(f"/api/v1/volumes/{vol.id}", headers=headers).json()["status"] == "READY"

    # 2) Valid multi-label GT (1 + 2 = bone block) binds cleanly
    gt_mask = np.zeros((32, 32, 24), dtype=np.uint8)
    gt_mask[10:16, 10:22, 6:18] = 1
    gt_mask[16:22, 10:22, 6:18] = 2
    gt_path = save_nifti_deterministic(gt_mask, np.eye(4), tmp_path / "gt.nii.gz", dtype=np.uint8)
    ok_gt = client.post(
        f"/api/v1/volumes/{vol.id}/ground-truth",
        headers=headers,
        files={"file": ("gt.nii.gz", gt_path.read_bytes(), "application/gzip")},
    )
    assert ok_gt.status_code == 201, ok_gt.text
    gt_id = ok_gt.json()["id"]
    assert sorted(ok_gt.json()["artifact_metadata"]["labels"]) == [1, 2]

    # Run bone preset to get candidate mask and STL
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post(
            "/api/v1/runs",
            headers=headers,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    r1_id = uuid.UUID(r1.json()["id"])
    _drive_run_sync(r1_id, sf, test_storage)
    d1 = client.get(f"/api/v1/runs/{r1_id}", headers=headers).json()
    by_id = {n["node_id"]: n for n in d1["nodes"]}
    cand_mask_id = by_id["bone_clean"]["artifacts"][0]["id"]
    cand_mesh_id = by_id["export_1"]["artifacts"][0]["id"]

    # 3) Mismatched artifact_type returns 400 INVALID_EVALUATION_PAIR
    bad_type = client.post(
        "/api/v1/evaluations",
        headers=headers,
        json={
            "volume_id": str(vol.id),
            "name": "bad type",
            "baseline_artifact_id": gt_id,
            "candidate_artifact_id": cand_mesh_id,
        },
    )
    assert bad_type.status_code == 400
    assert bad_type.json()["code"] == "INVALID_EVALUATION_PAIR"

    # Cross-volume returns 400 INVALID_EVALUATION_PAIR
    gt2 = client.post(
        f"/api/v1/volumes/{vol2.id}/ground-truth",
        headers=headers,
        files={"file": ("gt2.nii.gz", gt_path.read_bytes(), "application/gzip")},
    ).json()
    bad_vol = client.post(
        "/api/v1/evaluations",
        headers=headers,
        json={
            "volume_id": str(vol.id),
            "name": "cross vol",
            "baseline_artifact_id": gt2["id"],
            "candidate_artifact_id": cand_mask_id,
        },
    )
    assert bad_vol.status_code == 400
    assert bad_vol.json()["code"] == "INVALID_EVALUATION_PAIR"

    # 4) Valid mask evaluation succeeds with high Dice (>0.90) merging labels {1,2}
    with patch("app.workers.tasks_eval.run_evaluation_comparison.apply_async"):
        ev_resp = client.post(
            "/api/v1/evaluations",
            headers=headers,
            json={
                "volume_id": str(vol.id),
                "name": "Bone vs Multi-label GT",
                "baseline_artifact_id": gt_id,
                "candidate_artifact_id": cand_mask_id,
                "baseline_labels": [1, 2],
            },
        )
    assert ev_resp.status_code == 202, ev_resp.text
    ev_id = ev_resp.json()["id"]
    assert execute_evaluation_comparison(ev_id, session_factory=sf, storage=test_storage) == "SUCCEEDED"

    ev_detail = client.get(f"/api/v1/evaluations/{ev_id}", headers=headers).json()
    assert ev_detail["status"] == "SUCCEEDED"
    assert ev_detail["metrics"]["dice"] > 0.90
    assert ev_detail["baseline_artifact"]["id"] == gt_id

    # 5) Replacing GT referenced by evaluation returns 409 GT_IN_USE
    blocked_gt = client.post(
        f"/api/v1/volumes/{vol.id}/ground-truth",
        headers=headers,
        files={"file": ("gt_new.nii.gz", gt_path.read_bytes(), "application/gzip")},
    )
    assert blocked_gt.status_code == 409
    assert blocked_gt.json()["code"] == "GT_IN_USE"


def test_tc_c04_dicom_deid_zip_upload_and_export_audit(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    tmp_path: Path,
) -> None:
    admin_headers, _ = _create_user_and_headers(client, db_session, "p4a_dicom_admin", "ADMIN")
    zip_path = build_mock_phi_dicom_zip(tmp_path / "phi_ct.zip", num_slices=12, scout_slices=3)

    dispatched: list[tuple[str, str, str]] = []
    with patch(
        "app.workers.tasks_ingest.ingest_volume.apply_async",
        side_effect=lambda args, **_: dispatched.append(tuple(args)),
    ):
        up = client.post(
            "/api/v1/volumes",
            headers=admin_headers,
            files={"file": ("phi_ct.zip", zip_path.read_bytes(), "application/zip")},
        )
    assert up.status_code == 202, up.text
    vol_id = up.json()["id"]
    assert up.json()["source_format"] == "DICOM"

    run_ingest_volume(*dispatched[0])

    detail = client.get(f"/api/v1/volumes/{vol_id}", headers=admin_headers).json()
    assert detail["status"] == "PENDING_DEID_REVIEW"
    assert detail["deid_dicom_artifact_id"] is not None
    report_str = str(detail["deid_report"])
    for key, marker in MOCK_PHI_MARKERS.items():
        assert marker not in report_str, f"PHI '{key}' leaked in API deid_report"

    # Download dicom_deid.zip and verify zero PHI + synced file_meta + EXPORT_DICOM_ZIP audit
    dl = client.get(f"/api/v1/artifacts/{detail['deid_dicom_artifact_id']}/file", headers=admin_headers)
    assert dl.status_code == 200
    deid_zip = tmp_path / "downloaded_deid.zip"
    deid_zip.write_bytes(dl.content)
    with zipfile.ZipFile(str(deid_zip), "r") as zf:
        assert len(zf.namelist()) == 12
        for name in zf.namelist():
            raw = zf.read(name)
            for key, marker in MOCK_PHI_MARKERS.items():
                assert marker.encode("utf-8") not in raw, f"PHI '{key}' leaked in {name}"
            with zf.open(name) as fobj:
                ds = pydicom.dcmread(fobj)
            assert str(ds.file_meta.MediaStorageSOPInstanceUID) == str(ds.SOPInstanceUID)
            assert (0x0002, 0x0016) not in ds.file_meta

    audits = client.get("/api/v1/audit-logs?action_prefix=EXPORT_", headers=admin_headers).json()
    assert any(item["action"] == "EXPORT_DICOM_ZIP" for item in audits["items"])


def test_tc_c05_screenshot_and_offline_html_report(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    admin_headers, admin_user = _create_user_and_headers(client, db_session, "p4a_rep_admin", "ADMIN")
    vol, _ = _seed_ready_volume(db_session, test_storage, admin_user)
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post(
            "/api/v1/runs",
            headers=admin_headers,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    r1_id = uuid.UUID(r1.json()["id"])
    _drive_run_sync(r1_id, sf, test_storage)

    # Reject non-PNG
    bad_shot = client.post(
        f"/api/v1/runs/{r1_id}/screenshots",
        headers=admin_headers,
        files={"file": ("bad.png", b"not-a-png", "image/png")},
    )
    assert bad_shot.status_code == 400
    assert bad_shot.json()["code"] == "INVALID_PNG"

    # Valid PNG screenshot upload
    shot = client.post(
        f"/api/v1/runs/{r1_id}/screenshots",
        headers=admin_headers,
        files={"file": ("shot.png", _TINY_PNG, "image/png")},
        data={"caption": "骨骼三维前视图", "view_mode": "3D"},
    )
    assert shot.status_code == 201, shot.text
    assert shot.json()["artifact_type"] == "SCREENSHOT_PNG"

    # Synchronous self-contained offline HTML report
    rep = client.post(f"/api/v1/runs/{r1_id}/report", headers=admin_headers)
    assert rep.status_code == 201, rep.text
    assert rep.json()["artifact_type"] == "REPORT_HTML"
    rep_id = rep.json()["id"]

    dl = client.get(f"/api/v1/artifacts/{rep_id}/file", headers=admin_headers)
    assert dl.status_code == 200
    html_text = dl.content.decode("utf-8")
    assert "data:image/png;base64," in html_text
    assert "骨骼三维前视图" in html_text
    assert "不构成医疗器械诊断或临床治疗决策" in html_text
    assert "http://" not in html_text and "https://" not in html_text

    audits = client.get("/api/v1/audit-logs?action_prefix=EXPORT_", headers=admin_headers).json()
    assert any(item["action"] == "EXPORT_REPORT_HTML" for item in audits["items"])


def test_tc_c06_admin_user_management_and_instant_revocation(
    client: TestClient,
    db_session: Session,
) -> None:
    admin_headers, admin_user = _create_user_and_headers(client, db_session, "p4a_u_admin", "ADMIN")
    res_headers, _ = _create_user_and_headers(client, db_session, "p4a_u_res", "RESEARCHER")

    # Non-admin denied
    assert client.get("/api/v1/users", headers=res_headers).status_code == 403
    assert client.get("/api/v1/audit-logs", headers=res_headers).status_code == 403

    # Admin cannot disable self
    self_bad = client.patch(
        f"/api/v1/users/{admin_user.id}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert self_bad.status_code == 400
    assert self_bad.json()["code"] == "CANNOT_MODIFY_SELF_PRIVILEGE"

    # Admin creates new user, user logs in, then admin disables -> old JWT revoked immediately
    created = client.post(
        "/api/v1/users",
        headers=admin_headers,
        json={"username": "temp_doc", "password": "TempPassword1!", "role": "RESEARCHER"},
    )
    assert created.status_code == 201, created.text
    temp_id = created.json()["id"]

    login = client.post(
        "/api/v1/auth/login",
        json={"username": "temp_doc", "password": "TempPassword1!"},
    )
    assert login.status_code == 200
    temp_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=temp_headers).status_code == 200

    disabled = client.patch(
        f"/api/v1/users/{temp_id}",
        headers=admin_headers,
        json={"is_active": False},
    )
    assert disabled.status_code == 200
    assert disabled.json()["is_active"] is False

    # Existing valid JWT must fail immediately
    assert client.get("/api/v1/auth/me", headers=temp_headers).status_code == 401

    logs = client.get("/api/v1/audit-logs?action=USER_DISABLED", headers=admin_headers).json()
    assert logs["total"] >= 1
    assert logs["items"][0]["resource_id"] == temp_id
