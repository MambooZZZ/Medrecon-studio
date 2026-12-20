"""Control-plane DAG orchestration tasks on q_default (full implementation in Week 2)."""

from __future__ import annotations

from app.core.logging import get_logger
from app.workers.celery_app import celery_app

logger = get_logger(__name__)


@celery_app.task(name="app.workers.tasks_orchestrate.advance_run")
def advance_run(run_id: str) -> None:
    """Placeholder registered on q_default for Week 2 DAG scheduling engine."""
    logger.info("advance_run stub invoked for run_id=%s (scheduled for Week 2)", run_id)
