"""Phase 5a integration tests: WP-0 FIX-1~4, Gate 1 (TC-B04), Gate 2/SoD/Report (TC-B05),
Batches & Recycle Bin (TC-B07), Transfer & Dynamic SLA/Ops (TC-B09), Notifications, Account Security.
"""

from __future__ import annotations

import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient
from medrecon_engine.core.io import compute_sha256, save_nifti_deterministic
from medrecon_engine.core.registry import get_default_registry
from medrecon_engine.presets import get_preset_dag
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.core.rate_limit import clear_login_failures, is_login_rate_limited, record_login_failure
from app.core.security import hash_password
from app.core.storage import LocalVolumeStorage
from app.models.artifact import Artifact
from app.models.audit import AuditLog
from app.models.clinical import ClinicalRecord, Patient, Project
from app.models.pipeline import NodeExecution, PipelineRun, PipelineTemplate
from app.models.user import User
from app.models.volume import Volume
from app.services.orchestrator import TIMEOUT_GRACE_SECONDS, advance_run_and_dispatch
from app.services.project_service import ensure_project_access, get_or_create_default_project
from app.workers.celery_app import celery_app
from app.workers.tasks_compute import run_execute_node
from app.workers.tasks_ingest import run_ingest_volume

_SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))
from make_mock_phi_dicom import build_mock_phi_dicom_zip  # noqa: E402


def _create_user_and_headers(
    client: TestClient,
    db: Session,
    username: str,
    role: str,
    password: str = "Phase5aPass123!",
) -> tuple[dict[str, str], User]:
    user = User(
        id=uuid.uuid4(),
        username=username,
        password_hash=hash_password(password),
        role=role,
        display_name=f"{username}_display",
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, user


def _seed_ready_volume(
    db: Session,
    storage: LocalVolumeStorage,
    owner: User,
    *,
    project_id: uuid.UUID | None = None,
    code_suffix: str | None = None,
    all_air: bool = False,
) -> tuple[Volume, Artifact]:
    pid = project_id or get_or_create_default_project(db).id
    vol_id = uuid.uuid4()
    vol_code = f"CT-P5A-{(code_suffix or vol_id.hex[:6]).upper()}"
    arr = np.full((28, 28, 22), -1000.0, dtype=np.float32)
    if not all_air:
        arr[4:24, 4:24, 3:19] = 40.0
        arr[9:19, 9:19, 6:16] = 750.0
    aff = np.eye(4, dtype=np.float64)
    tmp = storage.make_temp_work_dir("p5a_seed_")
    raw_local = save_nifti_deterministic(arr, aff, tmp / "raw.nii.gz", dtype=np.int16)
    sha = compute_sha256(raw_local)
    size_bytes = raw_local.stat().st_size
    raw_key = storage.put_file_atomic(raw_local, f"volumes/{vol_id}/raw.nii.gz")

    vol = Volume(
        id=vol_id,
        code=vol_code,
        project_id=pid,
        modality="CT",
        source_format="NIFTI",
        dataset_source="test",
        status="READY",
        spatial_meta={
            "orientation_codes": "RAS",
            "shape": [28, 28, 22],
            "spacing_mm": [1.0, 1.0, 1.0],
            "hu_min": -1000.0,
            "hu_max": 750.0 if not all_air else -1000.0,
            "hu_valid": True,
            "thick_slice_warning": False,
        },
        deid_report={"profile": "nifti_header_strip", "stripped_header_field_count": 2},
        created_by=owner.id,
    )
    art = Artifact(
        id=uuid.uuid4(),
        volume_id=vol_id,
        run_id=None,
        source_node_execution_id=None,
        output_port="raw",
        artifact_type="CT_VOLUME_HU",
        storage_key=raw_key,
        preview_storage_key=raw_key,
        sha256=sha,
        size_bytes=size_bytes,
        artifact_metadata={"shape": [28, 28, 22]},
    )
    db.add(vol)
    db.flush()
    db.add(art)
    db.commit()
    return vol, art


def _drive_run_sync(run_id: uuid.UUID, sf: sessionmaker[Session], storage: LocalVolumeStorage) -> None:
    for _ in range(30):
        dispatched = advance_run_and_dispatch(
            run_id, session_factory=sf, storage=storage, dispatch_fn=lambda _: None
        )
        if not dispatched:
            with sf() as db:
                run = db.get(PipelineRun, run_id)
                if run and run.status in ("SUCCEEDED", "FAILED", "CANCELLED"):
                    return
            return
        for nid in dispatched:
            run_execute_node(str(nid), session_factory=sf, storage=storage, enqueue_advance=False)


# ── WP-0: FIX-1 ~ FIX-4 ─────────────────────────────────────────────────────


def test_wp0_fix1_to_fix4(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
) -> None:
    admin_h, admin_u = _create_user_and_headers(client, db_session, "fix_admin", "ADMIN")
    clin_h, clin_u = _create_user_and_headers(client, db_session, "fix_clin", "CLINICIAN")
    res_h, res_u = _create_user_and_headers(client, db_session, "fix_res", "RESEARCHER")

    # FIX-4: timeouts & grace & untouched engine default timeout_s=600
    assert celery_app.conf.task_soft_time_limit == 630
    assert celery_app.conf.task_time_limit == 720
    assert TIMEOUT_GRACE_SECONDS == 120
    reg = get_default_registry()
    assert reg.get("preprocess.denoise").timeout_s == 600

    # Create a PRIVATE project (only admin has access) + a volume inside it
    priv_proj = client.post(
        "/api/v1/projects",
        headers=admin_h,
        json={"code": "fix_priv", "name": "私有保密课题", "visibility": "PRIVATE"},
    )
    assert priv_proj.status_code == 201
    priv_pid = uuid.UUID(priv_proj.json()["id"])
    priv_vol, _ = _seed_ready_volume(db_session, test_storage, admin_u, project_id=priv_pid, code_suffix="PRIV")

    # Shared clinical record created by clinician
    rec_resp = client.post(
        "/api/v1/clinical-records",
        headers=clin_h,
        json={"anatomy_region": "胸部骨骼", "clinical_purpose": "术前建模", "priority": "NORMAL"},
    )
    assert rec_resp.status_code == 201
    rec_id = rec_resp.json()["id"]

    # FIX-1a: updating anatomy_region + unauthorized private volume_id must fail 403 WITHOUT mutating anatomy_region!
    bad_patch = client.patch(
        f"/api/v1/clinical-records/{rec_id}",
        headers=clin_h,
        json={"anatomy_region": "不应被写入", "volume_id": str(priv_vol.id)},
    )
    assert bad_patch.status_code == 403
    assert bad_patch.json()["code"] == "PROJECT_ACCESS_DENIED"
    check_rec = client.get(f"/api/v1/clinical-records/{rec_id}", headers=clin_h).json()
    assert check_rec["anatomy_region"] == "胸部骨骼"

    # FIX-1b: CLINICIAN cannot set IN_REVIEW / DELIVERED / APPROVED; nobody can set APPROVED via PATCH
    for forbidden_st in ("IN_REVIEW", "APPROVED", "DELIVERED"):
        r = client.patch(
            f"/api/v1/clinical-records/{rec_id}",
            headers=clin_h,
            json={"status": forbidden_st},
        )
        assert r.status_code == 403
        assert r.json()["code"] == "STATUS_CHANGE_FORBIDDEN"

    admin_approve_patch = client.patch(
        f"/api/v1/clinical-records/{rec_id}",
        headers=admin_h,
        json={"status": "APPROVED"},
    )
    assert admin_approve_patch.status_code == 403
    assert admin_approve_patch.json()["code"] == "STATUS_CHANGE_FORBIDDEN"

    # FIX-2: ensure_project_access writes audit log in an independent short tx without committing caller tx
    uncommitted_pat = Patient(
        id=uuid.uuid4(),
        project_id=get_or_create_default_project(db_session).id,
        anon_code="PAT-UNCOMMITTED-CHECK",
        display_alias="未提交对象",
        gender="U",
        created_by=res_u.id,
    )
    db_session.add(uncommitted_pat)
    try:
        ensure_project_access(db_session, res_u, priv_pid, resource_type="project", resource_id=priv_pid)
        assert False, "Expected 403"
    except Exception:
        pass
    db_session.rollback()
    # Uncommitted patient must NOT have been committed, while audit log MUST exist
    assert db_session.get(Patient, uncommitted_pat.id) is None
    denied_logs = db_session.execute(
        select(AuditLog).where(
            AuditLog.action == "PROJECT_ACCESS_DENIED",
            AuditLog.user_id == res_u.id,
        )
    ).scalars().all()
    assert len(denied_logs) >= 1

    # FIX-3: rate_limit closes clients cleanly via pool
    clear_login_failures("127.0.0.99", "rl_probe")
    assert record_login_failure("127.0.0.99", "rl_probe") >= 1
    limited, _ = is_login_rate_limited("127.0.0.99", "rl_probe")
    assert limited is False
    clear_login_failures("127.0.0.99", "rl_probe")


# ── TC-B04: Gate 1 DICOM De-identification Review & Release ──────────────────


def test_tc_b04_gate1_dicom_deid_review_block_approve_reject(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    tmp_path: Path,
) -> None:
    res_h, _ = _create_user_and_headers(client, db_session, "b04_res", "RESEARCHER")
    clin_h, _ = _create_user_and_headers(client, db_session, "b04_clin", "CLINICIAN")
    zip_path = build_mock_phi_dicom_zip(tmp_path / "gate1_phi.zip", num_slices=10, scout_slices=2)
    zip_bytes = zip_path.read_bytes()

    dispatched: list[tuple[str, str, str]] = []
    with patch(
        "app.workers.tasks_ingest.ingest_volume.apply_async",
        side_effect=lambda args, **_: dispatched.append(tuple(args)),
    ):
        up1 = client.post(
            "/api/v1/volumes",
            headers=res_h,
            files={"file": ("gate1_phi.zip", zip_bytes, "application/zip")},
        )
    assert up1.status_code == 202
    vol1_id = up1.json()["id"]
    run_ingest_volume(*dispatched[0])

    # DICOM lands in PENDING_DEID_REVIEW and notifies uploader
    v1 = client.get(f"/api/v1/volumes/{vol1_id}", headers=res_h).json()
    assert v1["status"] == "PENDING_DEID_REVIEW"
    dash_res = client.get("/api/v1/dashboard/summary", headers=res_h)
    assert dash_res.status_code == 200
    assert any(t["kind"] == "volume_deid" for t in dash_res.json()["todos"])
    notifs = client.get("/api/v1/notifications?unread_only=true", headers=res_h).json()
    assert any(n["type"] == "INGEST" and "待脱敏复核" in n["title"] for n in notifs["items"])

    # Triggering run before Gate 1 approval MUST return 409 DEID_REVIEW_REQUIRED
    blocked = client.post(
        "/api/v1/runs",
        headers=res_h,
        json={"volume_id": vol1_id, "dag_definition": get_preset_dag("ct_bone_recon")},
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "DEID_REVIEW_REQUIRED"

    # Link a clinical record (REQUESTED) and approve Gate 1 -> READY + record IMAGING_READY
    rec = client.post(
        "/api/v1/clinical-records",
        headers=clin_h,
        json={"anatomy_region": "胸部骨骼", "clinical_purpose": "门禁一测试", "volume_id": vol1_id},
    )
    assert rec.status_code == 201
    assert rec.json()["status"] == "REQUESTED"
    rec_id = rec.json()["id"]

    # Clinician cannot approve Gate 1
    assert client.post(f"/api/v1/volumes/{vol1_id}/approve-deid", headers=clin_h).status_code == 403

    approved = client.post(
        f"/api/v1/volumes/{vol1_id}/approve-deid",
        headers=res_h,
        json={"note": "已核验无明文 PHI"},
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "READY"
    assert client.get(f"/api/v1/clinical-records/{rec_id}", headers=clin_h).json()["status"] == "IMAGING_READY"

    # Now POST /runs succeeds (202)
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        ok_run = client.post(
            "/api/v1/runs",
            headers=res_h,
            json={"volume_id": vol1_id, "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    assert ok_run.status_code == 202

    # Second DICOM upload -> Gate 1 reject (empty reason -> 422/400, valid reason -> REJECTED)
    zip2 = build_mock_phi_dicom_zip(tmp_path / "gate1_phi2.zip", num_slices=10, scout_slices=0)
    with patch(
        "app.workers.tasks_ingest.ingest_volume.apply_async",
        side_effect=lambda args, **_: dispatched.append(tuple(args)),
    ):
        up2 = client.post(
            "/api/v1/volumes",
            headers=res_h,
            files={"file": ("gate1_phi2.zip", zip2.read_bytes(), "application/zip")},
        )
    vol2_id = up2.json()["id"]
    run_ingest_volume(*dispatched[1])

    empty_rej = client.post(
        f"/api/v1/volumes/{vol2_id}/reject-deid",
        headers=res_h,
        json={"reason": "   "},
    )
    assert empty_rej.status_code == 400
    rej = client.post(
        f"/api/v1/volumes/{vol2_id}/reject-deid",
        headers=res_h,
        json={"reason": "存在疑似烧录文字伪影，需重新脱敏"},
    )
    assert rej.status_code == 200
    assert rej.json()["status"] == "REJECTED"


# ── TC-B05: Gate 2 Review, RAS Comments, SoD, Rework, HTML Report VM ─────────


def test_tc_b05_gate2_review_sod_rework_and_report_vm(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    admin_h, _ = _create_user_and_headers(client, db_session, "b05_admin", "ADMIN")
    res_h, res_u = _create_user_and_headers(client, db_session, "b05_res", "RESEARCHER")
    rev_h, rev_u = _create_user_and_headers(client, db_session, "b05_rev", "REVIEWER")
    clin_h, _ = _create_user_and_headers(client, db_session, "b05_clin", "CLINICIAN")
    vol, _ = _seed_ready_volume(db_session, test_storage, res_u)
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # Create clinical record & run bone preset
    rec = client.post(
        "/api/v1/clinical-records",
        headers=clin_h,
        json={
            "anatomy_region": "胸部骨骼",
            "clinical_purpose": "3D 打印质控闭环",
            "priority": "URGENT",
            "volume_id": str(vol.id),
        },
    ).json()
    rec_id = rec["id"]

    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post(
            "/api/v1/runs",
            headers=res_h,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        ).json()
    r1_id = uuid.UUID(r1["id"])
    _drive_run_sync(r1_id, sf, test_storage)

    # Run terminal notification delivered to technician
    res_notifs = client.get("/api/v1/notifications", headers=res_h).json()["items"]
    assert any(n["type"] == "RUN" and "已完成" in n["title"] for n in res_notifs)

    # Bind primary_run_id and generate offline QC precheck plan
    client.patch(
        f"/api/v1/clinical-records/{rec_id}",
        headers=res_h,
        json={"primary_run_id": str(r1_id)},
    )
    plan_resp = client.post(
        f"/api/v1/clinical-records/{rec_id}/generate-plan",
        headers=res_h,
        json={"scale_type": "recon_qc_precheck", "clinical_assessment": {"reconstruction_goal": "TEACHING"}},
    )
    assert plan_resp.status_code == 200

    # Submit Round 1 review to reviewer
    rev1 = client.post(
        "/api/v1/reviews",
        headers=res_h,
        json={"run_id": str(r1_id), "assignee_id": str(rev_u.id), "record_id": rec_id},
    )
    assert rev1.status_code == 201, rev1.text
    rev1_id = rev1.json()["id"]
    assert rev1.json()["round_no"] == 1
    assert client.get(f"/api/v1/clinical-records/{rec_id}", headers=clin_h).json()["status"] == "IN_REVIEW"
    dash_rev = client.get("/api/v1/dashboard/summary", headers=rev_h)
    assert dash_rev.status_code == 200
    assert any(t["kind"] == "review_task" for t in dash_rev.json()["todos"])

    # SoD check: technician who triggered r1 cannot self-approve -> 409 SOD_VIOLATION
    sod_self = client.post(
        f"/api/v1/reviews/{rev1_id}/decide",
        headers=res_h,
        json={"decision": "APPROVED", "decision_note": "自审尝试"},
    )
    assert sod_self.status_code == 409
    assert sod_self.json()["code"] == "SOD_VIOLATION"

    # Clinician cannot decide -> 403
    assert (
        client.post(
            f"/api/v1/reviews/{rev1_id}/decide",
            headers=clin_h,
            json={"decision": "APPROVED"},
        ).status_code
        == 403
    )

    # Reviewer adds RAS coordinate comment -> transitions to IN_REVIEW
    c1 = client.post(
        f"/api/v1/reviews/{rev1_id}/comments",
        headers=rev_h,
        json={
            "defect_type": "TABLE_RESIDUAL",
            "severity": "MAJOR_REWORK",
            "ras_coords": [12.34, -45.67, 89.1],
            "content": "肋弓外侧存在少量检查床残留，请调整形态学参数后重跑",
        },
    )
    assert c1.status_code == 201
    assert c1.json()["ras_coords"] == [12.34, -45.67, 89.1]

    # REWORK_REQUIRED without decision_note -> 400
    bad_rework = client.post(
        f"/api/v1/reviews/{rev1_id}/decide",
        headers=rev_h,
        json={"decision": "REWORK_REQUIRED", "decision_note": "   "},
    )
    assert bad_rework.status_code == 400
    assert bad_rework.json()["code"] == "DECISION_NOTE_REQUIRED"

    # REWORK_REQUIRED with reason -> notifies technician & sets record back to RECONSTRUCTING
    rework = client.post(
        f"/api/v1/reviews/{rev1_id}/decide",
        headers=rev_h,
        json={"decision": "REWORK_REQUIRED", "decision_note": "请清理检查床残留后再提审"},
    )
    assert rework.status_code == 200
    assert rework.json()["status"] == "REWORK_REQUIRED"
    assert client.get(f"/api/v1/clinical-records/{rec_id}", headers=clin_h).json()["status"] == "RECONSTRUCTING"

    # Technician reruns (0 ms cache hit) and submits Round 2
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r2 = client.post(f"/api/v1/runs/{r1_id}/rerun", headers=res_h).json()
    r2_id = uuid.UUID(r2["id"])
    _drive_run_sync(r2_id, sf, test_storage)

    rev2 = client.post(
        "/api/v1/reviews",
        headers=res_h,
        json={"run_id": str(r2_id), "assignee_id": str(rev_u.id), "record_id": rec_id},
    )
    assert rev2.status_code == 201
    assert rev2.json()["round_no"] == 2
    rev2_id = rev2.json()["id"]

    # Add comment on round 2 then APPROVE
    client.post(
        f"/api/v1/reviews/{rev2_id}/comments",
        headers=rev_h,
        json={
            "defect_type": "OTHER",
            "severity": "MINOR",
            "ras_coords": [10.0, 20.0, 30.0],
            "content": "返工后边缘清晰，符合交付标准",
        },
    )
    ok_dec = client.post(
        f"/api/v1/reviews/{rev2_id}/decide",
        headers=rev_h,
        json={"decision": "APPROVED", "decision_note": "质控复核通过，准予定稿交付"},
    )
    assert ok_dec.status_code == 200
    assert ok_dec.json()["status"] == "APPROVED"
    assert client.get(f"/api/v1/clinical-records/{rec_id}", headers=clin_h).json()["status"] == "APPROVED"

    # Verify custom report_org_title + linked precheck + Gate 2 approval rendered in offline HTML report
    client.patch(
        "/api/v1/settings",
        headers=admin_h,
        json={"settings": {"report_org_title": "医工联合质控实验室"}},
    )
    rep = client.post(f"/api/v1/runs/{r2_id}/report", headers=rev_h)
    assert rep.status_code == 201
    html_text = client.get(f"/api/v1/artifacts/{rep.json()['id']}/file", headers=rev_h).text
    assert "医工联合质控实验室" in html_text
    assert "门禁二质控审阅签核结论" in html_text
    assert "质控复核通过，准予定稿交付" in html_text
    assert "(10.00, 20.00, 30.00) mm" in html_text
    assert "关联重建委托单与离线质控预检结果" in html_text
    assert rec["record_no"] in html_text


# ── TC-B07: Batch (1 Template x 3 Volumes + Rerun Failed) & Recycle Bin ──────


def test_tc_b07_batch_processing_rerun_failed_and_recycle_bin(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    admin_h, admin_u = _create_user_and_headers(client, db_session, "b07_admin", "ADMIN")
    res_h, res_u = _create_user_and_headers(client, db_session, "b07_res", "RESEARCHER")
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # Seed 1 preset template + 3 volumes (v3 all-air to trigger EMPTY_MASK FAILED)
    tmpl = PipelineTemplate(
        id=uuid.uuid4(),
        template_key="b07_bone",
        version=1,
        name="骨骼批处理模板",
        is_preset=True,
        is_active=True,
        dag_definition=get_preset_dag("ct_bone_recon"),
        created_by=admin_u.id,
    )
    db_session.add(tmpl)
    db_session.commit()

    v1, _ = _seed_ready_volume(db_session, test_storage, res_u, code_suffix="BAT1")
    v2, _ = _seed_ready_volume(db_session, test_storage, res_u, code_suffix="BAT2")
    v3, _ = _seed_ready_volume(db_session, test_storage, res_u, code_suffix="BAT3", all_air=True)

    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        b_resp = client.post(
            "/api/v1/batches",
            headers=res_h,
            json={
                "name": "胸部三例批量重建",
                "template_id": str(tmpl.id),
                "volume_ids": [str(v1.id), str(v2.id), str(v3.id)],
            },
        )
    assert b_resp.status_code == 202, b_resp.text
    batch_id = b_resp.json()["id"]
    assert len(b_resp.json()["runs"]) == 3

    for r_item in b_resp.json()["runs"]:
        _drive_run_sync(uuid.UUID(r_item["id"]), sf, test_storage)

    detail = client.get(f"/api/v1/batches/{batch_id}", headers=res_h).json()
    assert detail["succeeded_count"] == 2
    assert detail["failed_count"] == 1

    # Rerun failed -> creates 1 new run linked to failed parent run
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        rr = client.post(f"/api/v1/batches/{batch_id}/rerun-failed", headers=res_h)
    assert rr.status_code == 202
    assert rr.json()["rerun_count"] == 1
    assert len(rr.json()["new_run_ids"]) == 1

    # Recycle bin: soft-delete patient + volume, verify listing & restore
    pat = client.post(
        "/api/v1/patients",
        headers=res_h,
        json={"anon_code": "PAT-RB-001", "display_alias": "回收站测试对象"},
    ).json()
    assert client.delete(f"/api/v1/patients/{pat['id']}", headers=res_h).status_code == 204
    assert client.delete(f"/api/v1/volumes/{v1.id}", headers=res_h).status_code == 204

    rb = client.get("/api/v1/recycle-bin", headers=res_h).json()
    rb_keys = {(i["resource_type"], i["id"]) for i in rb["items"]}
    assert ("patient", pat["id"]) in rb_keys
    assert ("volume", str(v1.id)) in rb_keys

    res_pat = client.post(f"/api/v1/recycle-bin/patient/{pat['id']}/restore", headers=res_h)
    assert res_pat.status_code == 200 and res_pat.json()["restored"] is True
    res_vol = client.post(f"/api/v1/recycle-bin/volume/{v1.id}/restore", headers=res_h)
    assert res_vol.status_code == 200 and res_vol.json()["restored"] is True
    assert client.get(f"/api/v1/volumes/{v1.id}", headers=res_h).status_code == 200


# ── TC-B09: Review Transfer, Dynamic SLA, Settings, Ops Overview & Security ──


def test_tc_b09_transfer_dynamic_sla_ops_notifications_and_security(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    admin_h, _ = _create_user_and_headers(client, db_session, "b09_admin", "ADMIN")
    res_h, res_u = _create_user_and_headers(client, db_session, "b09_res", "RESEARCHER")
    rev1_h, rev1_u = _create_user_and_headers(client, db_session, "b09_rev1", "REVIEWER")
    rev2_h, rev2_u = _create_user_and_headers(client, db_session, "b09_rev2", "REVIEWER")
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    vol, _ = _seed_ready_volume(db_session, test_storage, res_u)
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post(
            "/api/v1/runs",
            headers=res_h,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        ).json()
    r1_id = uuid.UUID(r1["id"])
    _drive_run_sync(r1_id, sf, test_storage)

    # Submit to rev1, then transfer to rev2
    task = client.post(
        "/api/v1/reviews",
        headers=res_h,
        json={"run_id": str(r1_id), "assignee_id": str(rev1_u.id)},
    ).json()
    task_id = task["id"]

    tr = client.post(
        f"/api/v1/reviews/{task_id}/transfer",
        headers=rev1_h,
        json={"new_assignee_id": str(rev2_u.id), "reason": "工作负荷移交"},
    )
    assert tr.status_code == 200
    assert tr.json()["assignee_id"] == str(rev2_u.id)

    # rev1 can no longer decide -> 403; rev2 sees notification & can approve
    assert (
        client.post(
            f"/api/v1/reviews/{task_id}/decide",
            headers=rev1_h,
            json={"decision": "APPROVED"},
        ).status_code
        == 403
    )
    unread_rev2 = client.get("/api/v1/notifications/unread-count", headers=rev2_h).json()
    assert unread_rev2["unread_count"] >= 1
    assert client.post("/api/v1/notifications/read-all", headers=rev2_h).status_code == 200
    assert client.get("/api/v1/notifications/unread-count", headers=rev2_h).json()["unread_count"] == 0
    assert (
        client.post(
            f"/api/v1/reviews/{task_id}/decide",
            headers=rev2_h,
            json={"decision": "APPROVED", "decision_note": "转派核验通过"},
        ).status_code
        == 200
    )

    # Dynamic SLA via system_settings["urgent_sla_hours"]
    rec_resp = client.post(
        "/api/v1/clinical-records",
        headers=res_h,
        json={"anatomy_region": "肺实质", "clinical_purpose": "SLA 动态测试", "priority": "URGENT"},
    )
    rec_id = uuid.UUID(rec_resp.json()["id"])
    # Backdate created_at by 2 hours (under default 4h -> NOT overdue)
    db_rec = db_session.get(ClinicalRecord, rec_id)
    assert db_rec is not None
    db_rec.created_at = datetime.now(UTC) - timedelta(hours=2)
    db_session.commit()
    assert client.get(f"/api/v1/clinical-records/{rec_id}", headers=res_h).json()["sla_overdue"] is False

    # Lower urgent_sla_hours to 1 -> NOW overdue in both record detail & dashboard summary!
    upd = client.patch(
        "/api/v1/settings",
        headers=admin_h,
        json={"settings": {"urgent_sla_hours": 1}},
    )
    assert upd.status_code == 200
    assert client.get(f"/api/v1/clinical-records/{rec_id}", headers=res_h).json()["sla_overdue"] is True
    dash = client.get("/api/v1/dashboard/summary", headers=res_h).json()
    assert dash["urgent_overdue_count"] >= 1

    # Ops overview (ADMIN only; must not expose connection strings or secrets)
    assert client.get("/api/v1/ops/overview", headers=res_h).status_code == 403
    ops_resp = client.get("/api/v1/ops/overview", headers=admin_h)
    assert ops_resp.status_code == 200
    ops_text = ops_resp.text.lower()
    assert "postgresql://" not in ops_text
    assert "redis://" not in ops_text
    assert "jwt_secret" not in ops_text
    assert ops_resp.json()["checks"]["postgres"] == "ok"
    assert ops_resp.json()["urgent_sla_hours"] == 1.0

    # Account security: change-password, logout-all, admin force-logout & reset-password
    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=res_h,
            json={"old_password": "WrongPassword!", "new_password": "NewPassword123!"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/v1/auth/change-password",
            headers=res_h,
            json={"old_password": "Phase5aPass123!", "new_password": "Phase5aPass123!"},
        ).status_code
        == 400
    )
    cp = client.post(
        "/api/v1/auth/change-password",
        headers=res_h,
        json={"old_password": "Phase5aPass123!", "new_password": "NewPassword456!"},
    )
    assert cp.status_code == 200
    # Old token immediately revoked!
    assert client.get("/api/v1/auth/me", headers=res_h).status_code == 401

    # Re-login with new password, then logout-all -> revoked
    relogin = client.post(
        "/api/v1/auth/login",
        json={"username": "b09_res", "password": "NewPassword456!"},
    )
    assert relogin.status_code == 200
    res_h2 = {"Authorization": f"Bearer {relogin.json()['access_token']}"}
    assert client.post("/api/v1/auth/logout-all", headers=res_h2).status_code == 200
    assert client.get("/api/v1/auth/me", headers=res_h2).status_code == 401

    # Admin force-logout revokes rev2's active session immediately
    assert client.post(f"/api/v1/users/{rev2_u.id}/force-logout", headers=admin_h).status_code == 200
    assert client.get("/api/v1/auth/me", headers=rev2_h).status_code == 401

    # Admin reset-password revokes rev1's active session and allows login with reset password
    rp = client.post(
        f"/api/v1/users/{rev1_u.id}/reset-password",
        headers=admin_h,
        json={"new_password": "AdminReset789!"},
    )
    assert rp.status_code == 200
    assert client.get("/api/v1/auth/me", headers=rev1_h).status_code == 401
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "b09_rev1", "password": "AdminReset789!"},
        ).status_code
        == 200
    )


# ── Phase 5a Optional A & D: Consultation Messages, Word .docx Report & CSV Export ──


def test_phase5a_opt_a_consultation_and_opt_d_docx_and_csv(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    import base64
    import io
    from docx import Document

    from app.workers.tasks_eval import execute_evaluation_comparison

    admin_h, _ = _create_user_and_headers(client, db_session, "ad_admin", "ADMIN")
    res_h, res_u = _create_user_and_headers(client, db_session, "ad_res", "RESEARCHER")
    rev_h, rev_u = _create_user_and_headers(client, db_session, "ad_rev", "REVIEWER")
    clin_h, _ = _create_user_and_headers(client, db_session, "ad_clin", "CLINICIAN")
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # Create a PRIVATE project with only admin + researcher (reviewer NOT a member)
    priv_proj = client.post(
        "/api/v1/projects",
        headers=admin_h,
        json={"code": "ad_priv", "name": "私有讨论课题", "visibility": "PRIVATE"},
    ).json()
    priv_pid = uuid.UUID(priv_proj["id"])
    client.post(
        f"/api/v1/projects/{priv_pid}/members",
        headers=admin_h,
        json={"user_ids": [str(res_u.id)]},
    )

    # 1) Item A: RECORD consultation messages + incremental after_id + anti-PHI + private isolation
    vol, _ = _seed_ready_volume(db_session, test_storage, res_u)
    rec = client.post(
        "/api/v1/clinical-records",
        headers=clin_h,
        json={
            "anatomy_region": "胸部骨骼",
            "clinical_purpose": "讨论与双报告验收",
            "volume_id": str(vol.id),
        },
    ).json()
    rec_id = rec["id"]

    # Anti-PHI blocks phone number in consultation message
    phi_msg = client.post(
        "/api/v1/consultations/messages",
        headers=res_h,
        json={
            "scope_type": "RECORD",
            "scope_id": rec_id,
            "content": "请联系患者手机 13800138000",
        },
    )
    assert phi_msg.status_code == 400
    assert phi_msg.json()["code"] == "PHI_INPUT_REJECTED"

    # Valid message 1 from researcher -> notifies clinician requester
    m1 = client.post(
        "/api/v1/consultations/messages",
        headers=res_h,
        json={
            "scope_type": "RECORD",
            "scope_id": rec_id,
            "msg_type": "TEXT",
            "content": "已完成初版骨骼阈值清理，请审阅核查肋弓边缘。",
        },
    )
    assert m1.status_code == 201, m1.text
    m1_id = m1.json()["id"]

    clin_notifs = client.get("/api/v1/notifications?unread_only=true", headers=clin_h).json()["items"]
    assert any(n["type"] == "CONSULT" and rec["record_no"] in n["title"] for n in clin_notifs)

    # Valid message 2 from reviewer + incremental polling with after_id=m1_id
    m2 = client.post(
        "/api/v1/consultations/messages",
        headers=rev_h,
        json={
            "scope_type": "RECORD",
            "scope_id": rec_id,
            "msg_type": "TEXT",
            "content": "收到，我将在阅片器核对 3D 水密性。",
        },
    )
    assert m2.status_code == 201
    inc = client.get(
        f"/api/v1/consultations/messages?scope_type=RECORD&scope_id={rec_id}&after_id={m1_id}",
        headers=res_h,
    ).json()
    assert inc["total"] == 2
    assert len(inc["items"]) == 1
    assert inc["items"][0]["id"] == m2.json()["id"]

    # Private PROJECT consultation isolation: reviewer (non-member) -> 403 PROJECT_ACCESS_DENIED
    priv_denied = client.get(
        f"/api/v1/consultations/messages?scope_type=PROJECT&scope_id={priv_pid}",
        headers=rev_h,
    )
    assert priv_denied.status_code == 403
    assert priv_denied.json()["code"] == "PROJECT_ACCESS_DENIED"

    # 2) Item D: Run reconstruction, upload screenshot, bind precheck + Gate 2 approval, generate .docx report
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post(
            "/api/v1/runs",
            headers=res_h,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        ).json()
    r1_id = uuid.UUID(r1["id"])
    _drive_run_sync(r1_id, sf, test_storage)

    # Upload a tiny valid PNG screenshot
    tiny_png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
    )
    shot = client.post(
        f"/api/v1/runs/{r1_id}/screenshots",
        headers=res_h,
        files={"file": ("shot.png", tiny_png, "image/png")},
        data={"caption": "Word报告内嵌截图", "view_mode": "3D"},
    )
    assert shot.status_code == 201

    client.patch(
        f"/api/v1/clinical-records/{rec_id}",
        headers=res_h,
        json={"primary_run_id": str(r1_id)},
    )
    client.post(
        f"/api/v1/clinical-records/{rec_id}/generate-plan",
        headers=res_h,
        json={"scale_type": "recon_qc_precheck", "clinical_assessment": {"reconstruction_goal": "TEACHING"}},
    )
    rv = client.post(
        "/api/v1/reviews",
        headers=res_h,
        json={"run_id": str(r1_id), "assignee_id": str(rev_u.id), "record_id": rec_id},
    ).json()
    client.post(
        f"/api/v1/reviews/{rv['id']}/comments",
        headers=rev_h,
        json={
            "defect_type": "OTHER",
            "severity": "MINOR",
            "ras_coords": [5.5, -12.25, 33.0],
            "content": "Word报告签核批注核验",
        },
    )
    client.post(
        f"/api/v1/reviews/{rv['id']}/decide",
        headers=rev_h,
        json={"decision": "APPROVED", "decision_note": "Word报告定稿签收通过"},
    )

    docx_rep = client.post(f"/api/v1/runs/{r1_id}/report?format=docx", headers=rev_h)
    assert docx_rep.status_code == 201, docx_rep.text
    assert docx_rep.json()["artifact_type"] == "REPORT_DOCX"

    dl_docx = client.get(f"/api/v1/artifacts/{docx_rep.json()['id']}/file", headers=rev_h)
    assert dl_docx.status_code == 200
    assert "wordprocessingml.document" in dl_docx.headers["content-type"]

    parsed_doc = Document(io.BytesIO(dl_docx.content))
    full_text = "\n".join(
        [p.text for p in parsed_doc.paragraphs]
        + [cell.text for t in parsed_doc.tables for row in t.rows for cell in row.cells]
    )
    assert "门禁二质控审阅签核结论" in full_text
    assert "Word报告定稿签收通过" in full_text
    assert "(5.50, -12.25, 33.00) mm" in full_text
    assert rec["record_no"] in full_text
    assert len(parsed_doc.inline_shapes) >= 1  # Embedded PNG screenshot

    audits = client.get("/api/v1/audit-logs?action_prefix=EXPORT_", headers=admin_h).json()["items"]
    assert any(a["action"] == "EXPORT_REPORT_DOCX" for a in audits)

    # 3) Item D: Evaluation comparison + UTF-8 BOM CSV export + audit + private isolation
    d1 = client.get(f"/api/v1/runs/{r1_id}", headers=res_h).json()
    by_id = {n["node_id"]: n for n in d1["nodes"]}
    mask_art_id = by_id["bone_clean"]["artifacts"][0]["id"]
    with patch("app.workers.tasks_eval.run_evaluation_comparison.apply_async"):
        ev = client.post(
            "/api/v1/evaluations",
            headers=res_h,
            json={
                "volume_id": str(vol.id),
                "name": "自比对CSV导出校验",
                "baseline_artifact_id": mask_art_id,
                "candidate_artifact_id": mask_art_id,
            },
        ).json()
    assert execute_evaluation_comparison(ev["id"], session_factory=sf, storage=test_storage) == "SUCCEEDED"

    csv_resp = client.get(f"/api/v1/evaluations/export.csv?volume_id={vol.id}", headers=rev_h)
    assert csv_resp.status_code == 200, csv_resp.text
    assert csv_resp.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
    csv_text = csv_resp.content.decode("utf-8-sig")
    assert "对比名称" in csv_text
    assert "自比对CSV导出校验" in csv_text
    assert "1.0" in csv_text  # Dice=1.0 self comparison

    # Private project CSV export blocked for non-member
    assert (
        client.get(f"/api/v1/evaluations/export.csv?project_id={priv_pid}", headers=rev_h).status_code
        == 403
    )

    audits2 = client.get("/api/v1/audit-logs?action_prefix=EXPORT_", headers=admin_h).json()["items"]
    assert any(a["action"] == "EXPORT_EVALUATIONS_CSV" for a in audits2)
