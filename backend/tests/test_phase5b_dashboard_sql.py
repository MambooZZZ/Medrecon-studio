"""Phase 5b regression tests for SQL-pushed dashboard summary & analytics aggregations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password
from app.models.clinical import ClinicalCategory, ClinicalRecord, Project, ProjectMember
from app.models.governance import ReviewTask
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.user import User
from app.models.volume import Volume
from app.services.dashboard_service import get_dashboard_analytics
from app.services.project_service import DEFAULT_PROJECT_ID, get_or_create_default_project


def _mk_user(db: Session, username: str, role: str) -> User:
    u = User(
        username=username,
        password_hash=hash_password("StrongPass1!"),
        role=role,
        display_name=username,
        department="质控测试科",
        is_active=True,
    )
    db.add(u)
    db.commit()
    db.refresh(u)
    return u


def _hdr(user: User) -> dict[str, str]:
    token, _ = create_access_token(user.id)
    return {"Authorization": f"Bearer {token}"}


def test_dashboard_sql_analytics_empty_and_volume_fallback(
    client: TestClient, db_session: Session
) -> None:
    admin = _mk_user(db_session, "dash_empty_admin", "ADMIN")
    get_or_create_default_project(db_session)
    db_session.commit()

    # Empty database baseline
    s0 = client.get("/api/v1/dashboard/summary", headers=_hdr(admin))
    assert s0.status_code == 200
    assert s0.json()["accessible_volumes"] == 0
    assert s0.json()["total_runs"] == 0
    assert s0.json()["run_success_rate"] == 0.0

    a0 = client.get("/api/v1/dashboard/analytics?days=7", headers=_hdr(admin))
    assert a0.status_code == 200
    assert a0.json()["category_distribution"] == []
    assert len(a0.json()["daily_trend"]) == 7
    assert a0.json()["cache_hit_rate"] == 0.0

    # With volumes only (no clinical records), category distribution falls back to volumes
    v1 = Volume(
        code="CT-FALLBACK-1",
        project_id=DEFAULT_PROJECT_ID,
        source_format="NIFTI",
        status="READY",
        anatomy_region="胸部肺部",
        created_by=admin.id,
    )
    v2 = Volume(
        code="CT-FALLBACK-2",
        project_id=DEFAULT_PROJECT_ID,
        source_format="NIFTI",
        status="READY",
        anatomy_region="",
        created_by=admin.id,
    )
    db_session.add_all([v1, v2])
    db_session.commit()

    a1 = client.get("/api/v1/dashboard/analytics?days=7", headers=_hdr(admin))
    assert a1.status_code == 200
    cats = {item["name"]: item["count"] for item in a1.json()["category_distribution"]}
    assert cats == {"胸部肺部": 1, "通用 CT": 1}


def test_dashboard_sql_aggregations_accuracy_isolation_and_query_count(
    client: TestClient, db_session: Session, test_engine
) -> None:
    admin = _mk_user(db_session, "dash_sql_admin", "ADMIN")
    tech = _mk_user(db_session, "dash_sql_tech", "RESEARCHER")
    reviewer = _mk_user(db_session, "dash_sql_rev", "REVIEWER")
    get_or_create_default_project(db_session)

    # Private project visible ONLY to admin (tech/reviewer must not see its counts)
    priv_proj = Project(
        code="dash_priv_only",
        name="私密测试课题",
        visibility="PRIVATE",
        created_by=admin.id,
    )
    db_session.add(priv_proj)
    db_session.flush()
    db_session.add(ProjectMember(project_id=priv_proj.id, user_id=admin.id))

    cat_bone = ClinicalCategory(
        code="dash_cat_bone",
        name="骨骼三维重建",
        anatomy_region="骨骼",
        sort_order=1,
        is_active=True,
    )
    db_session.add(cat_bone)
    db_session.flush()

    now = datetime.now(UTC)
    two_days_ago = now - timedelta(days=2)
    old_date = now - timedelta(days=20)

    # Shared volumes: 6 PENDING_DEID_REVIEW (>5 to test exact pending_tasks_count) + 2 READY
    vols: list[Volume] = []
    for idx in range(6):
        vols.append(
            Volume(
                code=f"CT-DEID-{idx}",
                project_id=DEFAULT_PROJECT_ID,
                source_format="DICOM",
                status="PENDING_DEID_REVIEW",
                created_by=tech.id,
                created_at=now,
            )
        )
    v_ready_today = Volume(
        code="CT-READY-TODAY",
        project_id=DEFAULT_PROJECT_ID,
        source_format="NIFTI",
        status="READY",
        created_by=tech.id,
        created_at=now,
    )
    v_ready_2d = Volume(
        code="CT-READY-2D",
        project_id=DEFAULT_PROJECT_ID,
        source_format="NIFTI",
        status="READY",
        created_by=tech.id,
        created_at=two_days_ago,
    )
    v_priv = Volume(
        code="CT-PRIV-HIDDEN",
        project_id=priv_proj.id,
        source_format="NIFTI",
        status="READY",
        created_by=admin.id,
        created_at=now,
    )
    db_session.add_all([*vols, v_ready_today, v_ready_2d, v_priv])
    db_session.flush()

    # Runs: 1 SUCCEEDED (2d ago), 1 FAILED (today), 1 RUNNING (today), 1 old SUCCEEDED (20d ago), 1 private SUCCEEDED
    run_ok_2d = PipelineRun(
        volume_id=v_ready_2d.id,
        status="SUCCEEDED",
        dag_snapshot={"nodes": [], "edges": []},
        progress=1.0,
        triggered_by=tech.id,
        created_at=two_days_ago,
    )
    run_fail = PipelineRun(
        volume_id=v_ready_today.id,
        status="FAILED",
        dag_snapshot={"nodes": [], "edges": []},
        progress=0.5,
        triggered_by=tech.id,
        created_at=now,
    )
    run_running = PipelineRun(
        volume_id=v_ready_today.id,
        status="RUNNING",
        dag_snapshot={"nodes": [], "edges": []},
        progress=0.4,
        triggered_by=tech.id,
        created_at=now,
    )
    run_old = PipelineRun(
        volume_id=v_ready_2d.id,
        status="SUCCEEDED",
        dag_snapshot={"nodes": [], "edges": []},
        progress=1.0,
        triggered_by=tech.id,
        created_at=old_date,
    )
    run_priv = PipelineRun(
        volume_id=v_priv.id,
        status="SUCCEEDED",
        dag_snapshot={"nodes": [], "edges": []},
        progress=1.0,
        triggered_by=admin.id,
        created_at=now,
    )
    db_session.add_all([run_ok_2d, run_fail, run_running, run_old, run_priv])
    db_session.flush()

    # Nodes for operator cache & estimated saved time:
    # op.a: 1 computed (4.0s via timestamps) + 2 cache hits -> saved = 2 * 4.0 = 8.0s
    # op.b: 1 computed (2000ms via metrics.duration_ms) + 1 cache hit -> saved = 2.0s
    # op.c: 0 computed + 1 cache hit -> fallback 1500ms -> saved = 1.5s
    # Total saved = 11.5s; hits = 4, computed = 2, hit_rate = 66.7%
    t0 = now - timedelta(seconds=10)
    db_session.add_all(
        [
            NodeExecution(
                run_id=run_ok_2d.id,
                node_id="n1",
                operator_id="op.a",
                operator_version="1.0.0",
                status="SUCCEEDED",
                cache_hit=False,
                started_at=t0,
                finished_at=t0 + timedelta(seconds=4),
            ),
            NodeExecution(
                run_id=run_ok_2d.id,
                node_id="n2",
                operator_id="op.a",
                operator_version="1.0.0",
                status="SUCCEEDED",
                cache_hit=True,
            ),
            NodeExecution(
                run_id=run_old.id,
                node_id="n3",
                operator_id="op.a",
                operator_version="1.0.0",
                status="SUCCEEDED",
                cache_hit=True,
            ),
            NodeExecution(
                run_id=run_ok_2d.id,
                node_id="n4",
                operator_id="op.b",
                operator_version="1.0.0",
                status="SUCCEEDED",
                cache_hit=False,
                metrics={"duration_ms": 2000},
            ),
            NodeExecution(
                run_id=run_ok_2d.id,
                node_id="n5",
                operator_id="op.b",
                operator_version="1.0.0",
                status="SUCCEEDED",
                cache_hit=True,
            ),
            NodeExecution(
                run_id=run_ok_2d.id,
                node_id="n6",
                operator_id="op.c",
                operator_version="1.0.0",
                status="SUCCEEDED",
                cache_hit=True,
            ),
            # Private run node must not leak to tech
            NodeExecution(
                run_id=run_priv.id,
                node_id="p1",
                operator_id="op.priv",
                operator_version="1.0.0",
                status="SUCCEEDED",
                cache_hit=True,
            ),
        ]
    )

    # Clinical records: 1 urgent overdue (REQUESTED), 1 normal (IN_REVIEW), 1 private (REQUESTED)
    rec_overdue = ClinicalRecord(
        record_no="CR-SQL-001",
        project_id=DEFAULT_PROJECT_ID,
        category_id=cat_bone.id,
        requester_id=tech.id,
        anatomy_region="胸部骨骼",
        clinical_purpose="加急验证",
        priority="URGENT",
        status="REQUESTED",
        created_at=now - timedelta(hours=6),
    )
    rec_review = ClinicalRecord(
        record_no="CR-SQL-002",
        project_id=DEFAULT_PROJECT_ID,
        requester_id=tech.id,
        anatomy_region="肺实质",
        clinical_purpose="常规重建",
        priority="NORMAL",
        status="IN_REVIEW",
        created_at=now,
    )
    rec_priv = ClinicalRecord(
        record_no="CR-SQL-PRIV",
        project_id=priv_proj.id,
        requester_id=admin.id,
        anatomy_region="私密部位",
        clinical_purpose="私密课题",
        priority="URGENT",
        status="REQUESTED",
        created_at=now - timedelta(hours=8),
    )
    db_session.add_all([rec_overdue, rec_review, rec_priv])
    db_session.flush()

    # Open review task assigned to reviewer
    db_session.add(
        ReviewTask(
            run_id=run_ok_2d.id,
            record_id=rec_review.id,
            round_no=1,
            status="PENDING_REVIEW",
            submitted_by=tech.id,
            assignee_id=reviewer.id,
        )
    )
    db_session.commit()

    # Check tech summary (exact pending count = 1 pending record + 6 PENDING_DEID_REVIEW + 1 active run = 8)
    tech_sum = client.get("/api/v1/dashboard/summary", headers=_hdr(tech))
    assert tech_sum.status_code == 200, tech_sum.text
    ts = tech_sum.json()
    assert ts["accessible_volumes"] == 8  # 6 deid + 2 ready; private volume excluded
    assert ts["total_runs"] == 4  # 2 succeeded + 1 failed + 1 running; private run excluded
    assert ts["run_success_rate"] == 66.7  # 2 succeeded / 3 terminal
    assert ts["avg_cache_hit_rate"] == 66.7  # 4 hits / 6 succeeded nodes
    assert ts["total_records"] == 2
    assert ts["urgent_overdue_count"] == 1
    assert ts["pending_tasks_count"] == 8  # verifies no 5-item cap truncation on count
    assert ts["todos"][0]["sla_overdue"] is True
    assert len(ts["recent_runs"]) == 4

    # Check reviewer summary sees assigned review task & excludes private project
    rev_sum = client.get("/api/v1/dashboard/summary", headers=_hdr(reviewer))
    assert rev_sum.status_code == 200
    rs = rev_sum.json()
    assert any(t["kind"] == "review_task" for t in rs["todos"])
    assert rs["total_records"] == 2

    # Check tech analytics (days=7 excludes 20d-old run from daily_trend but includes it in totals)
    tech_ana = client.get("/api/v1/dashboard/analytics?days=7", headers=_hdr(tech))
    assert tech_ana.status_code == 200, tech_ana.text
    ta = tech_ana.json()
    assert len(ta["daily_trend"]) == 7
    assert {c["name"]: c["count"] for c in ta["category_distribution"]} == {
        "骨骼三维重建": 1,
        "肺实质": 1,
    }
    assert {s["status"]: s["count"] for s in ta["record_statuses"]} == {
        "IN_REVIEW": 1,
        "REQUESTED": 1,
    }
    assert {s["status"]: s["count"] for s in ta["run_statuses"]} == {
        "FAILED": 1,
        "RUNNING": 1,
        "SUCCEEDED": 2,
    }
    assert ta["cache_hit_nodes"] == 4
    assert ta["computed_nodes"] == 2
    assert ta["cache_hit_rate"] == 66.7
    assert ta["estimated_saved_seconds"] == 11.5
    assert [op["operator_id"] for op in ta["by_operator"]] == ["op.a", "op.b", "op.c"]

    day_map = {pt["date"]: pt for pt in ta["daily_trend"]}
    today_key = now.date().isoformat()
    two_days_key = two_days_ago.date().isoformat()
    assert day_map[today_key]["volumes"] == 7  # 6 deid + 1 ready_today
    assert day_map[today_key]["runs"] == 2  # fail + running
    assert day_map[today_key]["succeeded_runs"] == 0
    assert day_map[two_days_key]["volumes"] == 1
    assert day_map[two_days_key]["runs"] == 1
    assert day_map[two_days_key]["succeeded_runs"] == 1

    # Verify O(1) SQL statement count for get_dashboard_analytics
    sql_count = 0

    def _count_sql(*_args, **_kwargs) -> None:
        nonlocal sql_count
        sql_count += 1

    event.listen(test_engine, "before_cursor_execute", _count_sql)
    try:
        res = get_dashboard_analytics(db_session, current_user=tech, days=14)
        assert res.cache_hit_nodes == 4
    finally:
        event.remove(test_engine, "before_cursor_execute", _count_sql)

    assert sql_count <= 10, f"Expected O(1) SQL queries (<=10), got {sql_count}"
