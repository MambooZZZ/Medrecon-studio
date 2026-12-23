"""Phase 4b integration tests: TC-B01, TC-B02, TC-B03, TC-B06, TC-B08(rate limit), categories, templates, dashboard."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.rate_limit import clear_login_failures
from app.core.security import create_access_token, hash_password
from app.models.artifact import Artifact
from app.models.audit import AuditLog
from app.models.clinical import ClinicalRecord, Project
from app.models.pipeline import NodeExecution, PipelineRun, PipelineTemplate
from app.models.user import User
from app.models.volume import Volume
from app.services.category_service import ensure_default_categories
from app.services.project_service import DEFAULT_PROJECT_ID, get_or_create_default_project


def _mk_user(db: Session, username: str, password: str, role: str, display_name: str | None = None) -> User:
    u = User(
        username=username,
        password_hash=hash_password(password),
        role=role,
        display_name=display_name or username,
        department="测试科室",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _auth_headers(user: User) -> dict[str, str]:
    token, _ = create_access_token(user.id)
    return {"Authorization": f"Bearer {token}"}


def test_tc_b01_default_shared_project_and_backward_compat(
    client: TestClient, db_session: Session
) -> None:
    admin = _mk_user(db_session, "b01_admin", "StrongPass1!", "ADMIN")
    clinician = _mk_user(db_session, "b01_doc", "StrongPass1!", "CLINICIAN")

    # Legacy ORM volume without project_id stays visible to all roles
    vol = Volume(
        code="CT-LEGACY-001",
        source_format="NIFTI",
        status="READY",
        created_by=admin.id,
    )
    db_session.add(vol)
    db_session.commit()

    projects_resp = client.get("/api/v1/projects", headers=_auth_headers(clinician))
    assert projects_resp.status_code == 200
    items = projects_resp.json()
    assert any(p["code"] == "default" and p["visibility"] == "SHARED" for p in items)

    vols_resp = client.get("/api/v1/volumes", headers=_auth_headers(clinician))
    assert vols_resp.status_code == 200
    assert any(v["code"] == "CT-LEGACY-001" for v in vols_resp.json()["items"])

    detail = client.get(f"/api/v1/volumes/{vol.id}", headers=_auth_headers(clinician))
    assert detail.status_code == 200
    assert detail.json()["code"] == "CT-LEGACY-001"


def test_tc_b02_private_project_whitelist_isolation_and_audit(
    client: TestClient, db_session: Session, test_storage
) -> None:
    admin = _mk_user(db_session, "b02_admin", "StrongPass1!", "ADMIN")
    tech_a = _mk_user(db_session, "b02_tech_a", "StrongPass1!", "RESEARCHER")
    tech_b = _mk_user(db_session, "b02_tech_b", "StrongPass1!", "RESEARCHER")

    # Create PRIVATE project and whitelist only tech_a
    p_resp = client.post(
        "/api/v1/projects",
        headers=_auth_headers(admin),
        json={
            "code": "priv_thorax",
            "name": "私密胸外课题",
            "department": "胸外科",
            "visibility": "PRIVATE",
        },
    )
    assert p_resp.status_code == 201, p_resp.text
    priv_id = p_resp.json()["id"]

    # Default project cannot be switched to PRIVATE
    default_proj = get_or_create_default_project(db_session)
    db_session.commit()
    bad_upd = client.patch(
        f"/api/v1/projects/{default_proj.id}",
        headers=_auth_headers(admin),
        json={"visibility": "PRIVATE"},
    )
    assert bad_upd.status_code == 400
    assert bad_upd.json()["code"] == "DEFAULT_PROJECT_PROTECTED"

    mem_resp = client.post(
        f"/api/v1/projects/{priv_id}/members",
        headers=_auth_headers(admin),
        json={"user_ids": [str(tech_a.id)]},
    )
    assert mem_resp.status_code == 200
    assert len(mem_resp.json()) == 1

    # Seed patient, volume, artifact, run, clinical record inside PRIVATE project
    pat = client.post(
        "/api/v1/patients",
        headers=_auth_headers(tech_a),
        json={
            "project_id": priv_id,
            "anon_code": "PAT-PRIV-001",
            "display_alias": "患者-P01",
        },
    )
    assert pat.status_code == 201, pat.text
    pat_id = pat.json()["id"]

    vol = Volume(
        code="CT-PRIV-001",
        project_id=uuid.UUID(priv_id),
        patient_id=uuid.UUID(pat_id),
        source_format="NIFTI",
        status="READY",
        created_by=tech_a.id,
    )
    db_session.add(vol)
    db_session.flush()

    dummy_path = test_storage.make_temp_work_dir("priv_art") / "mesh.stl"
    dummy_path.write_bytes(b"MedRecon binary STL SPACE=RAS" + b"\x00" * 100)
    art_key = test_storage.put_file_atomic(dummy_path, f"volumes/{vol.id}/mesh.stl")
    art = Artifact(
        volume_id=vol.id,
        output_port="mesh",
        artifact_type="MESH_STL",
        storage_key=art_key,
        sha256="a" * 64,
        size_bytes=129,
    )
    db_session.add(art)
    run = PipelineRun(
        volume_id=vol.id,
        status="SUCCEEDED",
        dag_snapshot={"nodes": [], "edges": []},
        progress=1.0,
        triggered_by=tech_a.id,
    )
    db_session.add(run)
    db_session.commit()

    rec = client.post(
        "/api/v1/clinical-records",
        headers=_auth_headers(tech_a),
        json={
            "project_id": priv_id,
            "patient_id": pat_id,
            "volume_id": str(vol.id),
            "anatomy_region": "胸部骨骼",
            "clinical_purpose": "术前规划",
        },
    )
    assert rec.status_code == 201, rec.text
    rec_id = rec.json()["id"]

    # tech_b: hidden from lists
    b_hdr = _auth_headers(tech_b)
    assert all(p["id"] != priv_id for p in client.get("/api/v1/projects", headers=b_hdr).json())
    assert client.get("/api/v1/volumes", headers=b_hdr).json()["total"] == 0
    assert client.get("/api/v1/patients", headers=b_hdr).json()["total"] == 0
    assert client.get("/api/v1/clinical-records", headers=b_hdr).json()["total"] == 0
    assert client.get("/api/v1/runs", headers=b_hdr).json()["total"] == 0

    # tech_b: direct access blocked with 403 PROJECT_ACCESS_DENIED
    for url in (
        f"/api/v1/volumes/{vol.id}",
        f"/api/v1/patients/{pat_id}",
        f"/api/v1/clinical-records/{rec_id}",
        f"/api/v1/runs/{run.id}",
        f"/api/v1/artifacts/{art.id}/file",
    ):
        r = client.get(url, headers=b_hdr)
        assert r.status_code == 403, f"{url} -> {r.status_code} {r.text}"
        assert r.json()["code"] == "PROJECT_ACCESS_DENIED"

    denied_audits = (
        db_session.execute(
            select(AuditLog).where(
                AuditLog.action == "PROJECT_ACCESS_DENIED",
                AuditLog.user_id == tech_b.id,
            )
        )
        .scalars()
        .all()
    )
    assert len(denied_audits) >= 5

    # Whitelisting tech_b immediately grants access
    add_b = client.post(
        f"/api/v1/projects/{priv_id}/members",
        headers=_auth_headers(admin),
        json={"user_ids": [str(tech_b.id)]},
    )
    assert add_b.status_code == 200
    assert client.get(f"/api/v1/volumes/{vol.id}", headers=b_hdr).status_code == 200
    assert client.get(f"/api/v1/clinical-records/{rec_id}", headers=b_hdr).status_code == 200


def test_tc_b03_clinician_rbac_and_anti_phi_validation(
    client: TestClient, db_session: Session, test_storage
) -> None:
    admin = _mk_user(db_session, "b03_admin", "StrongPass1!", "ADMIN")
    clinician = _mk_user(db_session, "b03_doc", "StrongPass1!", "CLINICIAN")
    reviewer = _mk_user(db_session, "b03_rev", "StrongPass1!", "REVIEWER")
    c_hdr = _auth_headers(clinician)

    # Anti-PHI: 18-digit resident ID rejected
    bad_id = client.post(
        "/api/v1/patients",
        headers=c_hdr,
        json={
            "anon_code": "PAT-PHI-1",
            "display_alias": "患者A",
            "notes": "证件 610102199001011234",
        },
    )
    assert bad_id.status_code == 400
    assert bad_id.json()["code"] == "PHI_INPUT_REJECTED"

    # Anti-PHI: 11-digit mobile rejected
    bad_phone = client.post(
        "/api/v1/patients",
        headers=c_hdr,
        json={
            "anon_code": "PAT-PHI-2",
            "display_alias": "患者B",
            "notes": "联系 13800138000",
        },
    )
    assert bad_phone.status_code == 400
    assert bad_phone.json()["code"] == "PHI_INPUT_REJECTED"

    # Clean anonymized patient & clinical request succeed
    ok_pat = client.post(
        "/api/v1/patients",
        headers=c_hdr,
        json={
            "anon_code": "PAT-OK-001",
            "display_alias": "患者-C01",
            "gender": "M",
            "age_group": "40-49岁",
        },
    )
    assert ok_pat.status_code == 201, ok_pat.text

    # CLINICIAN cannot upload volumes, trigger runs, or manage users/projects
    up = client.post(
        "/api/v1/volumes",
        headers=c_hdr,
        files={"file": ("tiny.nii.gz", b"abc", "application/gzip")},
    )
    assert up.status_code == 403
    assert client.post("/api/v1/runs", headers=c_hdr, json={"volume_id": str(uuid.uuid4())}).status_code == 403
    assert client.get("/api/v1/users", headers=c_hdr).status_code == 403
    assert (
        client.post(
            "/api/v1/projects",
            headers=c_hdr,
            json={"code": "nope", "name": "Nope", "visibility": "SHARED"},
        ).status_code
        == 403
    )

    # DICOM_ZIP download restricted to ADMIN / RESEARCHER
    vol = Volume(code="CT-ZIP-GUARD", source_format="DICOM", status="READY", created_by=admin.id)
    db_session.add(vol)
    db_session.flush()
    zpath = test_storage.make_temp_work_dir("zip_guard") / "dicom_deid.zip"
    zpath.write_bytes(b"PK\x03\x04dummy")
    zkey = test_storage.put_file_atomic(zpath, f"volumes/{vol.id}/dicom_deid.zip")
    zart = Artifact(
        volume_id=vol.id,
        output_port="deid_dicom",
        artifact_type="DICOM_ZIP",
        storage_key=zkey,
        sha256="b" * 64,
        size_bytes=10,
    )
    db_session.add(zart)
    db_session.commit()

    assert client.get(f"/api/v1/artifacts/{zart.id}/file", headers=c_hdr).status_code == 403
    assert client.get(f"/api/v1/artifacts/{zart.id}/file", headers=_auth_headers(reviewer)).status_code == 403
    assert client.get(f"/api/v1/artifacts/{zart.id}/file", headers=_auth_headers(admin)).status_code == 200


def test_tc_b06_rule_engine_plan_persistence_and_sla(
    client: TestClient, db_session: Session
) -> None:
    tech = _mk_user(db_session, "b06_tech", "StrongPass1!", "RESEARCHER")
    ensure_default_categories(db_session)
    hdr = _auth_headers(tech)

    cats = client.get("/api/v1/clinical-categories", headers=hdr).json()
    assert len(cats) == 5

    vol = Volume(
        code="CT-PLAN-001",
        project_id=DEFAULT_PROJECT_ID,
        source_format="NIFTI",
        status="READY",
        spatial_meta={"spacing_mm": [0.7, 0.7, 4.0], "thick_slice_warning": True, "hu_valid": True},
        created_by=tech.id,
    )
    # Ensure default project exists before inserting FK
    get_or_create_default_project(db_session)
    db_session.add(vol)
    db_session.flush()
    run = PipelineRun(
        volume_id=vol.id,
        status="SUCCEEDED",
        dag_snapshot={"nodes": [], "edges": []},
        progress=1.0,
        triggered_by=tech.id,
    )
    db_session.add(run)
    db_session.flush()
    node = NodeExecution(
        run_id=run.id,
        node_id="decimate",
        operator_id="mesh.decimate_and_export",
        operator_version="1.0.0",
        status="SUCCEEDED",
        cache_hit=True,
        metrics={
            "pre_decimation_volume_cm3": 360.5,
            "surface_area_cm2": 910.2,
            "faces": 180000,
            "is_watertight": True,
        },
    )
    db_session.add(node)
    db_session.commit()

    rec_resp = client.post(
        "/api/v1/clinical-records",
        headers=hdr,
        json={
            "volume_id": str(vol.id),
            "category_id": cats[0]["id"],
            "anatomy_region": "右侧肋骨",
            "clinical_purpose": "术前钢板规划",
            "priority": "URGENT",
        },
    )
    assert rec_resp.status_code == 201, rec_resp.text
    rec_id = rec_resp.json()["id"]

    # Bind primary run
    upd = client.patch(
        f"/api/v1/clinical-records/{rec_id}",
        headers=hdr,
        json={"primary_run_id": str(run.id)},
    )
    assert upd.status_code == 200

    # 1) Reconstruction QC precheck: PRINT_3D + non-watertight + thick slice -> BLOCK
    bad_node = NodeExecution(
        run_id=run.id,
        node_id="export_bad",
        operator_id="mesh.decimate_and_export",
        operator_version="1.0.0",
        status="SUCCEEDED",
        cache_hit=False,
        finished_at=datetime.now(UTC) + timedelta(seconds=1),
        metrics={
            "pre_decimation_volume_cm3": 360.5,
            "surface_area_cm2": 910.2,
            "faces": 350000,
            "is_watertight": False,
        },
    )
    db_session.add(bad_node)
    db_session.commit()

    gen_block = client.post(
        f"/api/v1/clinical-records/{rec_id}/generate-plan",
        headers=hdr,
        json={
            "channel": "rule",
            "scale_type": "recon_qc_precheck",
            "clinical_assessment": {
                "reconstruction_goal": "PRINT_3D",
                "focus_area": "右侧肋骨",
                "artifact_risk": "LOW_CONTRAST",
                "expected_watertight": True,
                "target_max_faces": 300000,
            },
            "findings_markdown": "薄皮质区域疑似存在小孔洞，需复核水密性",
        },
    )
    assert gen_block.status_code == 200, gen_block.text
    block_plan = gen_block.json()["reference_plan"]
    assert block_plan["scale_type"] == "recon_qc_precheck"
    assert block_plan["rule_plan"]["severity_grade"] == "BLOCK"
    assert block_plan["llm_status"] == "DISABLED"
    assert "不构成医疗器械诊断" in block_plan["disclaimer"]
    assert any("非水密" in f for f in block_plan["rule_plan"]["risk_flags"])
    assert any("层厚预警" in f for f in block_plan["rule_plan"]["risk_flags"])
    assert any("超出设定上限" in f for f in block_plan["rule_plan"]["risk_flags"])

    # Persistence check after reload GET
    fetched = client.get(f"/api/v1/clinical-records/{rec_id}", headers=hdr)
    assert fetched.status_code == 200
    assert fetched.json()["reference_plan"]["rule_plan"]["severity_grade"] == "BLOCK"
    assert fetched.json()["primary_run_detail"]["id"] == str(run.id)

    # 2) Benchmark protocol: declared GT without EvaluationComparison -> PARTIAL
    gen_bench = client.post(
        f"/api/v1/clinical-records/{rec_id}/generate-plan",
        headers=hdr,
        json={
            "channel": "rule",
            "scale_type": "benchmark_protocol",
            "clinical_assessment": {
                "dataset_source": "PUBLIC_OPEN",
                "has_ground_truth": True,
                "require_deid_audit": False,
                "reproducibility_note": "冻结平滑迭代 10 次作为对照基线",
            },
        },
    )
    assert gen_bench.status_code == 200, gen_bench.text
    bench_plan = gen_bench.json()["reference_plan"]
    assert bench_plan["scale_type"] == "benchmark_protocol"
    assert bench_plan["rule_plan"]["severity_grade"] == "PARTIAL"
    assert any("尚未关联任何 3D 量化对比评测" in f for f in bench_plan["rule_plan"]["risk_flags"])

    # 3) Legacy trauma_triage payload stored in DB gracefully normalizes without emergency triage text
    rec_obj = db_session.get(ClinicalRecord, uuid.UUID(rec_id))
    assert rec_obj is not None
    rec_obj.clinical_assessment = {"scale_type": "trauma_triage", "fatal_injuries": ["张力性气胸"]}
    db_session.commit()
    gen_legacy = client.post(
        f"/api/v1/clinical-records/{rec_id}/generate-plan",
        headers=hdr,
        json={"channel": "rule"},
    )
    assert gen_legacy.status_code == 200, gen_legacy.text
    legacy_plan = gen_legacy.json()["reference_plan"]
    assert legacy_plan["scale_type"] == "recon_qc_precheck"
    assert any("旧版评估模板" in f for f in legacy_plan["rule_plan"]["risk_flags"])
    assert "静脉补液" not in legacy_plan["rule_plan"]["summary"]
    assert "抢救" not in " ".join(legacy_plan["rule_plan"]["action_items"])

    # Backdate created_at > 4h to verify URGENT SLA overdue on dashboard
    rec_obj = db_session.get(ClinicalRecord, uuid.UUID(rec_id))
    assert rec_obj is not None
    rec_obj.created_at = datetime.now(UTC) - timedelta(hours=5)
    db_session.commit()

    summary = client.get("/api/v1/dashboard/summary", headers=hdr)
    assert summary.status_code == 200
    sbody = summary.json()
    assert sbody["urgent_overdue_count"] == 1
    assert sbody["todos"][0]["sla_overdue"] is True
    assert sbody["avg_cache_hit_rate"] == 50.0

    analytics = client.get("/api/v1/dashboard/analytics?days=7", headers=hdr)
    assert analytics.status_code == 200
    abody = analytics.json()
    assert len(abody["daily_trend"]) == 7
    assert abody["cache_hit_nodes"] == 1


def test_tc_b08_login_rate_limit_and_template_metadata_patch(
    client: TestClient, db_session: Session
) -> None:
    admin = _mk_user(db_session, "b08_admin", "StrongPass1!", "ADMIN")
    clear_login_failures("testclient", "b08_admin")
    try:
        for _ in range(5):
            r = client.post(
                "/api/v1/auth/login",
                json={"username": "b08_admin", "password": "wrong-password"},
            )
            assert r.status_code == 401
        blocked = client.post(
            "/api/v1/auth/login",
            json={"username": "b08_admin", "password": "wrong-password"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["code"] == "LOGIN_RATE_LIMITED"

        rl_audit = db_session.execute(
            select(AuditLog).where(AuditLog.action == "AUTH_LOGIN_RATE_LIMITED")
        ).scalars().first()
        assert rl_audit is not None
    finally:
        clear_login_failures("testclient", "b08_admin")

    # Category create/toggle & Template PATCH metadata only
    hdr = _auth_headers(admin)
    c_new = client.post(
        "/api/v1/clinical-categories",
        headers=hdr,
        json={"code": "pelvis_test", "name": "骨盆测试", "anatomy_region": "骨盆", "sort_order": 50},
    )
    assert c_new.status_code == 201
    cid = c_new.json()["id"]
    c_off = client.patch(f"/api/v1/clinical-categories/{cid}", headers=hdr, json={"is_active": False})
    assert c_off.status_code == 200
    assert all(c["id"] != cid for c in client.get("/api/v1/clinical-categories", headers=hdr).json())
    assert any(
        c["id"] == cid
        for c in client.get("/api/v1/clinical-categories?include_inactive=true", headers=hdr).json()
    )

    tmpl = PipelineTemplate(
        template_key="meta_test",
        version=1,
        name="原模板名",
        is_preset=False,
        is_active=True,
        dag_definition={"nodes": [], "edges": []},
    )
    db_session.add(tmpl)
    db_session.commit()
    patched = client.patch(
        f"/api/v1/templates/{tmpl.id}",
        headers=hdr,
        json={"name": "新模板名", "description": "仅修改元数据", "is_active": False, "tags": ["胸外"]},
    )
    assert patched.status_code == 200
    assert patched.json()["name"] == "新模板名"
    assert patched.json()["is_active"] is False
    assert all(t["id"] != str(tmpl.id) for t in client.get("/api/v1/templates", headers=hdr).json()["items"])
    assert any(
        t["id"] == str(tmpl.id)
        for t in client.get("/api/v1/templates?include_inactive=true", headers=hdr).json()["items"]
    )
