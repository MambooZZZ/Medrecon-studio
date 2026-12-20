"""Integration tests against real PostgreSQL + Redis for DAG scheduling, caching, and fault tolerance."""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import numpy as np
import redis
from fastapi.testclient import TestClient
from medrecon_engine.core.io import compute_sha256, save_nifti_deterministic
from medrecon_engine.presets import get_preset_dag
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.core.security import hash_password
from app.core.storage import LocalVolumeStorage
from app.models.artifact import Artifact
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.services.orchestrator import advance_run_and_dispatch, trigger_reconcile_throttled
from app.workers.tasks_compute import run_execute_node


def _create_user_and_headers(client: TestClient, db: Session, username: str, role: str) -> tuple[dict[str, str], User]:
    user = User(username=username, password_hash=hash_password("Pass12345!"), role=role, is_active=True)
    db.add(user)
    db.commit()
    db.refresh(user)
    resp = client.post("/api/v1/auth/login", json={"username": username, "password": "Pass12345!"})
    assert resp.status_code == 200
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}, user


def _seed_ready_synthetic_volume(
    db: Session,
    storage: LocalVolumeStorage,
    owner: User,
    *,
    all_air: bool = False,
) -> tuple[Volume, Artifact]:
    arr = np.full((32, 32, 24), -1000.0, dtype=np.float32)
    if not all_air:
        arr[4:28, 4:28, 3:21] = 40.0   # body soft tissue
        arr[10:22, 10:22, 6:18] = 600.0  # bone block

    vol_id = uuid.uuid4()
    tmp_raw = storage.make_temp_work_dir("seed_") / "raw.nii.gz"
    save_nifti_deterministic(arr, np.eye(4), tmp_raw, dtype=np.int16)
    sha = compute_sha256(tmp_raw)
    size = tmp_raw.stat().st_size
    raw_key = storage.put_file_atomic(tmp_raw, f"volumes/{vol_id}/raw.nii.gz")

    vol = Volume(
        id=vol_id,
        code=f"CT-TEST-{vol_id.hex[:6].upper()}",
        modality="CT",
        source_format="NIFTI",
        dataset_source="test",
        status="READY",
        spatial_meta={
            "shape": [32, 32, 24],
            "spacing_mm": [1.0, 1.0, 1.0],
            "affine_4x4": np.eye(4).tolist(),
            "orientation_codes": "RAS",
            "hu_min": float(np.min(arr)),
            "hu_max": float(np.max(arr)),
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


def _drive_run_synchronously(
    run_id: uuid.UUID,
    sf: sessionmaker[Session],
    storage: LocalVolumeStorage,
) -> None:
    """Drain a DAG run deterministically using the real advance_run + execute_node functions."""
    for _ in range(30):
        dispatched = advance_run_and_dispatch(
            run_id,
            session_factory=sf,
            storage=storage,
            dispatch_fn=lambda _nid: None,
        )
        with sf() as db:
            queued_ids = list(
                db.execute(
                    select(NodeExecution.id).where(
                        NodeExecution.run_id == run_id,
                        NodeExecution.status == "QUEUED",
                    )
                )
                .scalars()
                .all()
            )
            run_status = db.execute(
                select(PipelineRun.status).where(PipelineRun.id == run_id)
            ).scalar_one()
        if run_status in ("SUCCEEDED", "FAILED", "CANCELLED"):
            return
        assert queued_ids or dispatched, f"Run {run_id} stalled in status={run_status}"
        for qid in queued_ids:
            run_execute_node(
                str(qid),
                session_factory=sf,
                storage=storage,
                enqueue_advance=False,
            )
    raise AssertionError(f"Run {run_id} did not reach terminal state within 30 rounds")


def test_operators_templates_and_runs_api_guards(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
) -> None:
    res_headers, res_user = _create_user_and_headers(client, db_session, "res_api", "RESEARCHER")
    rev_headers, _ = _create_user_and_headers(client, db_session, "rev_api", "REVIEWER")

    ops_resp = client.get("/api/v1/operators", headers=rev_headers)
    assert ops_resp.status_code == 200
    ops = ops_resp.json()
    assert len(ops) == 9
    assert all(op["params_schema"].get("properties") is not None for op in ops)

    # Immutable template versioning
    bone_dag = get_preset_dag("ct_bone_recon")
    t1 = client.post(
        "/api/v1/templates",
        headers=res_headers,
        json={"template_key": "custom_bone", "name": "Custom Bone v1", "dag_definition": bone_dag},
    )
    assert t1.status_code == 201, t1.text
    assert t1.json()["version"] == 1

    t2 = client.post(
        "/api/v1/templates",
        headers=res_headers,
        json={"template_key": "custom_bone", "name": "Custom Bone v2", "dag_definition": bone_dag},
    )
    assert t2.status_code == 201
    assert t2.json()["version"] == 2

    versions = client.get("/api/v1/templates/custom_bone/versions", headers=rev_headers).json()
    assert [v["version"] for v in versions] == [2, 1]

    # REVIEWER cannot trigger runs
    vol, _ = _seed_ready_synthetic_volume(db_session, test_storage, res_user)
    assert (
        client.post(
            "/api/v1/runs",
            headers=rev_headers,
            json={"volume_id": str(vol.id), "template_id": t1.json()["id"]},
        ).status_code
        == 403
    )

    # Non-READY volume returns 409 VOLUME_NOT_READY (SRS FR-6.1 / FR-4.3 gate)
    vol.status = "INGESTING"
    db_session.commit()
    not_ready = client.post(
        "/api/v1/runs",
        headers=res_headers,
        json={"volume_id": str(vol.id), "template_id": t1.json()["id"]},
    )
    assert not_ready.status_code == 409
    assert not_ready.json()["code"] == "VOLUME_NOT_READY"

    vol.status = "READY"
    db_session.commit()

    # Invalid DAG returns 400 INVALID_DAG
    bad_dag = client.post(
        "/api/v1/runs",
        headers=res_headers,
        json={"volume_id": str(vol.id), "dag_definition": {"nodes": [], "edges": []}},
    )
    assert bad_dag.status_code == 400
    assert bad_dag.json()["code"] == "INVALID_DAG"

    # Valid run creation returns 202 and blocks DELETE while active
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        run_resp = client.post(
            "/api/v1/runs",
            headers=res_headers,
            json={"volume_id": str(vol.id), "template_id": t1.json()["id"]},
        )
    assert run_resp.status_code == 202, run_resp.text
    run_id = run_resp.json()["id"]
    assert run_resp.json()["triggered_by"] == str(res_user.id)

    del_active = client.delete(f"/api/v1/runs/{run_id}", headers=res_headers)
    assert del_active.status_code == 409
    assert del_active.json()["code"] == "RUN_IS_ACTIVE"


def test_concurrent_advance_run_never_double_dispatches_join_node(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    headers, user = _create_user_and_headers(client, db_session, "res_conc", "RESEARCHER")
    vol, _ = _seed_ready_synthetic_volume(db_session, test_storage, user)
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        resp = client.post(
            "/api/v1/runs",
            headers=headers,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    run_id = uuid.UUID(resp.json()["id"])

    # Run denoise_1 -> bone_thresh & body_thresh -> body_clean until bone_in_body is ready.
    for _ in range(4):
        advance_run_and_dispatch(run_id, session_factory=sf, storage=test_storage, dispatch_fn=lambda _: None)
        with sf() as db:
            queued = list(
                db.execute(
                    select(NodeExecution).where(
                        NodeExecution.run_id == run_id,
                        NodeExecution.status == "QUEUED",
                    )
                )
                .scalars()
                .all()
            )
            if any(n.node_id == "bone_in_body" for n in queued):
                break
            for n in queued:
                run_execute_node(str(n.id), session_factory=sf, storage=test_storage, enqueue_advance=False)

    # Reset bone_in_body to PENDING (if already queued in previous step) so 4 threads race to dispatch it.
    with sf() as db:
        join_node = db.execute(
            select(NodeExecution).where(
                NodeExecution.run_id == run_id,
                NodeExecution.node_id == "bone_in_body",
            )
        ).scalar_one()
        join_node.status = "PENDING"
        join_node.queued_at = None
        db.commit()

    barrier = threading.Barrier(4)
    dispatched_all: list[uuid.UUID] = []
    lock = threading.Lock()

    def _race() -> None:
        barrier.wait()
        ids = advance_run_and_dispatch(
            run_id,
            session_factory=sf,
            storage=test_storage,
            dispatch_fn=lambda _nid: None,
        )
        with lock:
            dispatched_all.extend(ids)

    threads = [threading.Thread(target=_race) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len(dispatched_all) == 1, f"Expected exactly 1 dispatch, got {dispatched_all}"


def test_cache_hit_on_downstream_param_change_and_invalidation_when_file_missing(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    headers, user = _create_user_and_headers(client, db_session, "res_cache", "RESEARCHER")
    vol, _ = _seed_ready_synthetic_volume(db_session, test_storage, user)
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # Run 1: full bone preset
    dag1 = get_preset_dag("ct_bone_recon")
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post("/api/v1/runs", headers=headers, json={"volume_id": str(vol.id), "dag_definition": dag1})
    run1_id = uuid.UUID(r1.json()["id"])
    _drive_run_synchronously(run1_id, sf, test_storage)

    detail1 = client.get(f"/api/v1/runs/{run1_id}", headers=headers).json()
    assert detail1["status"] == "SUCCEEDED"
    assert detail1["progress"] == 1.0
    assert all(not n["cache_hit"] for n in detail1["nodes"])

    # Run 2: change ONLY mesh.smooth.iterations (10 -> 15)
    dag2 = get_preset_dag("ct_bone_recon")
    for node in dag2["nodes"]:
        if node.get("id") == "smooth_1":
            node["params"]["iterations"] = 15
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r2 = client.post("/api/v1/runs", headers=headers, json={"volume_id": str(vol.id), "dag_definition": dag2})
    run2_id = uuid.UUID(r2.json()["id"])
    _drive_run_synchronously(run2_id, sf, test_storage)

    detail2 = client.get(f"/api/v1/runs/{run2_id}", headers=headers).json()
    assert detail2["status"] == "SUCCEEDED"
    by_id2 = {n["node_id"]: n for n in detail2["nodes"]}
    for upstream_id in ("denoise_1", "bone_thresh", "body_thresh", "body_clean", "bone_in_body", "bone_clean", "mc_1"):
        assert by_id2[upstream_id]["cache_hit"] is True
        assert by_id2[upstream_id]["metrics"]["duration_ms"] == 0
        assert by_id2[upstream_id]["cache_source_node_id"] is not None
        assert len(by_id2[upstream_id]["artifacts"]) >= 1
    assert by_id2["smooth_1"]["cache_hit"] is False
    assert by_id2["export_1"]["cache_hit"] is False

    # Delete physical file of denoise_1 cached output -> Run 3 MUST miss cache for denoise_1!
    denoise_key = by_id2["denoise_1"]["artifacts"][0]["storage_key"]
    test_storage.resolve_path(denoise_key).unlink()
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r3 = client.post("/api/v1/runs", headers=headers, json={"volume_id": str(vol.id), "dag_definition": dag2})
    run3_id = uuid.UUID(r3.json()["id"])
    _drive_run_synchronously(run3_id, sf, test_storage)

    detail3 = client.get(f"/api/v1/runs/{run3_id}", headers=headers).json()
    assert detail3["status"] == "SUCCEEDED"
    by_id3 = {n["node_id"]: n for n in detail3["nodes"]}
    assert by_id3["denoise_1"]["cache_hit"] is False


def test_skipped_propagation_and_broker_dispatch_failure(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    headers, user = _create_user_and_headers(client, db_session, "res_fail", "RESEARCHER")
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    # 1) All-air volume triggers EMPTY_MASK at marching_cubes -> downstream SKIPPED, run FAILED.
    empty_vol, _ = _seed_ready_synthetic_volume(db_session, test_storage, user, all_air=True)
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r1 = client.post(
            "/api/v1/runs",
            headers=headers,
            json={"volume_id": str(empty_vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    run1_id = uuid.UUID(r1.json()["id"])
    _drive_run_synchronously(run1_id, sf, test_storage)
    d1 = client.get(f"/api/v1/runs/{run1_id}", headers=headers).json()
    by_id = {n["node_id"]: n for n in d1["nodes"]}
    assert d1["status"] == "FAILED"
    assert by_id["mc_1"]["status"] == "FAILED"
    assert "EMPTY_MASK" in (by_id["mc_1"]["error_message"] or "")
    assert by_id["smooth_1"]["status"] == "SKIPPED"
    assert by_id["export_1"]["status"] == "SKIPPED"

    # 2) Broker dispatch error immediately marks node FAILED and converges downstream SKIPPED.
    ok_vol, _ = _seed_ready_synthetic_volume(db_session, test_storage, user)
    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        r2 = client.post(
            "/api/v1/runs",
            headers=headers,
            json={"volume_id": str(ok_vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    run2_id = uuid.UUID(r2.json()["id"])

    def _boom(_nid: uuid.UUID) -> None:
        raise RuntimeError("redis down")

    advance_run_and_dispatch(run2_id, session_factory=sf, storage=test_storage, dispatch_fn=_boom)
    d2 = client.get(f"/api/v1/runs/{run2_id}", headers=headers).json()
    assert d2["status"] == "FAILED"
    by_id2 = {n["node_id"]: n for n in d2["nodes"]}
    assert by_id2["denoise_1"]["status"] == "FAILED"
    assert "Broker dispatch error" in (by_id2["denoise_1"]["error_message"] or "")
    assert by_id2["export_1"]["status"] == "SKIPPED"


def test_running_timeout_reconcile_throttle_and_zombie_worker_discard(
    client: TestClient,
    db_session: Session,
    test_storage: LocalVolumeStorage,
    test_engine,
) -> None:
    headers, user = _create_user_and_headers(client, db_session, "res_to", "RESEARCHER")
    vol, _ = _seed_ready_synthetic_volume(db_session, test_storage, user)
    sf = sessionmaker(bind=test_engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with patch("app.workers.tasks_orchestrate.advance_run.apply_async"):
        resp = client.post(
            "/api/v1/runs",
            headers=headers,
            json={"volume_id": str(vol.id), "dag_definition": get_preset_dag("ct_bone_recon")},
        )
    run_id = uuid.UUID(resp.json()["id"])

    # Redis 30s throttle key prevents duplicate reconcile enqueueing.
    r_client = redis.from_url(get_settings().redis_url)
    throttle_key = f"reconcile:throttle:{run_id}"
    r_client.delete(throttle_key)
    try:
        enqueued: list[uuid.UUID] = []
        assert trigger_reconcile_throttled(run_id, redis_client=r_client, enqueue_fn=enqueued.append) is True
        assert trigger_reconcile_throttled(run_id, redis_client=r_client, enqueue_fn=enqueued.append) is False
        assert len(enqueued) == 1
    finally:
        r_client.delete(throttle_key)
        r_client.close()

    # Dispatch denoise_1 and simulate timeout while worker is mid-flight.
    advance_run_and_dispatch(run_id, session_factory=sf, storage=test_storage, dispatch_fn=lambda _: None)
    with sf() as db:
        denoise = db.execute(
            select(NodeExecution).where(
                NodeExecution.run_id == run_id,
                NodeExecution.node_id == "denoise_1",
            )
        ).scalar_one()
        denoise_id = denoise.id

    def _simulate_timeout_mid_run() -> None:
        with sf() as db:
            n = db.get(NodeExecution, denoise_id)
            assert n is not None and n.status == "RUNNING"
            n.started_at = datetime.now(UTC) - timedelta(seconds=900)
            db.commit()
        advance_run_and_dispatch(run_id, session_factory=sf, storage=test_storage, dispatch_fn=lambda _: None)

    outcome = run_execute_node(
        str(denoise_id),
        session_factory=sf,
        storage=test_storage,
        after_finish_hook=_simulate_timeout_mid_run,
        enqueue_advance=False,
    )
    assert outcome == "DISCARDED"

    with sf() as db:
        reloaded = db.get(NodeExecution, denoise_id)
        assert reloaded is not None and reloaded.status == "FAILED"
        art_count = db.execute(
            select(func.count(Artifact.id)).where(Artifact.source_node_execution_id == denoise_id)
        ).scalar_one()
        assert art_count == 0
