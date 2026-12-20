"""Control-plane DAG orchestration tasks running on q_default."""

from __future__ import annotations

import uuid

from app.core.logging import get_logger
from app.services.orchestrator import advance_run_and_dispatch
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


@celery_app.task(name="app.workers.tasks_orchestrate.advance_run")
def advance_run(run_id: str) -> None:
    """Advance ready DAG nodes and reconcile RUNNING timeouts in a FOR UPDATE transaction."""
    logger.info("advance_run executing for run_id=%s", run_id)
    advance_run_and_dispatch(uuid.UUID(run_id))
