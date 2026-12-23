"""Celery application configured per blueprint v2.5 §4.4 (2 queues, PG single source of truth)."""

from __future__ import annotations

from celery import Celery

from app.core.config import get_settings

settings = get_settings()

celery_app = Celery(
    "medrecon",
    broker=settings.redis_url,
    include=[
        "app.workers.tasks_orchestrate",
        "app.workers.tasks_ingest",
        "app.workers.tasks_compute",
        "app.workers.tasks_eval",
    ],
)

celery_app.conf.update(
    task_acks_late=True,
    task_reject_on_worker_lost=False,
    worker_prefetch_multiplier=1,
    broker_transport_options={"visibility_timeout": 1800},
    task_soft_time_limit=630,
    task_time_limit=720,
    worker_max_tasks_per_child=20,
    task_ignore_result=True,
    task_default_queue="q_compute",
    task_routes={
        "app.workers.tasks_orchestrate.advance_run": {"queue": "q_default"},
    },
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
)
