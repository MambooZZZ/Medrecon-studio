"""Operations overview service (read-only component health, queue depths, storage usage, recent failures).

Strictly exposes NO connection strings, credentials, or secrets, and writes NO Redis state keys.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta

import redis
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.storage import StorageBackend
from app.models.governance import ReviewTask
from app.models.pipeline import NodeExecution, PipelineRun
from app.models.volume import Volume
from app.schemas.governance import OpsFailedRunRead, OpsOverviewRead
from app.services.setting_service import get_urgent_sla_hours


def _scan_storage_usage(storage: StorageBackend) -> tuple[int, int]:
    total_bytes = 0
    file_count = 0
    root = storage.root
    if not root.exists():
        return 0, 0
    for dirpath, _dirnames, filenames in os.walk(root):
        for fname in filenames:
            try:
                st = os.stat(os.path.join(dirpath, fname))
                total_bytes += st.st_size
                file_count += 1
            except OSError:
                continue
    return total_bytes, file_count


def get_ops_overview(db: Session, storage: StorageBackend) -> OpsOverviewRead:
    checks: dict[str, str] = {"postgres": "error", "redis": "error", "storage": "error"}
    queues: dict[str, int | None] = {"q_default": None, "q_compute": None}

    try:
        db.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception:
        checks["postgres"] = "error"

    settings = get_settings()
    r_client: redis.Redis | None = None
    try:
        r_client = redis.Redis.from_url(
            settings.redis_url,
            socket_connect_timeout=1.5,
            socket_timeout=1.5,
        )
        r_client.ping()
        checks["redis"] = "ok"
        queues["q_default"] = int(r_client.llen("q_default"))
        queues["q_compute"] = int(r_client.llen("q_compute"))
    except Exception:
        checks["redis"] = "error"
    finally:
        if r_client is not None:
            try:
                r_client.close()
            except Exception:
                pass

    try:
        storage.ensure_dirs()
        checks["storage"] = "ok"
    except Exception:
        checks["storage"] = "error"

    storage_bytes, storage_files = _scan_storage_usage(storage)

    now = datetime.now(UTC)
    since_24h = now - timedelta(hours=24)

    failed_runs = list(
        db.execute(
            select(PipelineRun)
            .where(
                PipelineRun.deleted_at.is_(None),
                PipelineRun.status == "FAILED",
                PipelineRun.created_at >= since_24h,
            )
            .order_by(PipelineRun.created_at.desc())
            .limit(20)
        )
        .scalars()
        .all()
    )
    failed_vol_ids = {r.volume_id for r in failed_runs}
    vol_map = (
        dict(db.execute(select(Volume.id, Volume.code).where(Volume.id.in_(failed_vol_ids))).all())
        if failed_vol_ids
        else {}
    )
    failed_run_ids = [r.id for r in failed_runs]
    err_by_run: dict = {}
    if failed_run_ids:
        err_rows = db.execute(
            select(NodeExecution.run_id, NodeExecution.node_id, NodeExecution.error_message).where(
                NodeExecution.run_id.in_(failed_run_ids),
                NodeExecution.status == "FAILED",
            )
        ).all()
        for rid, nid, msg in err_rows:
            if rid not in err_by_run and msg:
                err_by_run[rid] = f"[{nid}] {msg}"

    failed_run_items = [
        OpsFailedRunRead(
            id=r.id,
            volume_code=vol_map.get(r.volume_id),
            error_summary=err_by_run.get(r.id, "节点执行失败"),
            created_at=r.created_at,
            finished_at=r.finished_at,
        )
        for r in failed_runs
    ]

    failed_volumes_24h = int(
        db.execute(
            select(func.count(Volume.id)).where(
                Volume.deleted_at.is_(None),
                Volume.status == "FAILED",
                Volume.created_at >= since_24h,
            )
        ).scalar_one()
    )
    active_runs_count = int(
        db.execute(
            select(func.count(PipelineRun.id)).where(
                PipelineRun.deleted_at.is_(None),
                PipelineRun.status.in_(("QUEUED", "RUNNING", "CANCELLING")),
            )
        ).scalar_one()
    )
    pending_deid_count = int(
        db.execute(
            select(func.count(Volume.id)).where(
                Volume.deleted_at.is_(None),
                Volume.status == "PENDING_DEID_REVIEW",
            )
        ).scalar_one()
    )
    pending_reviews_count = int(
        db.execute(
            select(func.count(ReviewTask.id)).where(
                ReviewTask.status.in_(("PENDING_REVIEW", "IN_REVIEW"))
            )
        ).scalar_one()
    )

    overall = "ok" if all(v == "ok" for v in checks.values()) else "degraded"
    return OpsOverviewRead(
        status=overall,
        checks=checks,
        queues=queues,
        storage_usage_bytes=storage_bytes,
        storage_file_count=storage_files,
        failed_runs_24h=failed_run_items,
        failed_volumes_24h=failed_volumes_24h,
        active_runs_count=active_runs_count,
        pending_deid_volumes_count=pending_deid_count,
        pending_reviews_count=pending_reviews_count,
        urgent_sla_hours=get_urgent_sla_hours(db),
        checked_at=now,
    )
