"""Celery application (Redis broker/backend)."""

from __future__ import annotations

from celery import Celery

from app.config import get_settings
from app.utils.logging import configure_logging

settings = get_settings()
configure_logging(settings.log_level, settings.log_json)

celery_app = Celery(
    "grounded_rag",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=["app.ingestion.tasks", "app.tasks.evaluation_tasks"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    task_acks_late=True,  # re-delivered if a worker dies mid-task (ingestion is idempotent)
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    task_time_limit=60 * 60,
    task_soft_time_limit=55 * 60,
    task_routes={"app.ingestion.tasks.*": {"queue": "ingestion"}},
    broker_connection_retry_on_startup=True,
    result_expires=24 * 3600,
)
