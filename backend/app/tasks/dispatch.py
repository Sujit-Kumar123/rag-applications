"""Background job dispatch.

Production: Celery workers. When ``CELERY_TASK_ALWAYS_EAGER=true`` (local dev /
tests without a worker), jobs run in-process as FastAPI background tasks.
"""

from __future__ import annotations

import uuid

from fastapi import BackgroundTasks

from app.config import get_settings
from app.utils.logging import get_logger

log = get_logger(__name__)


async def _run_ingestion_inline(document_id: uuid.UUID, force: bool) -> None:
    from app.ingestion.tasks import run_ingestion

    try:
        await run_ingestion(document_id, force=force)
    except Exception:  # already recorded on the document row
        log.exception("inline_ingestion_failed", document_id=str(document_id))


async def _run_evaluation_inline(run_id: uuid.UUID) -> None:
    from app.tasks.evaluation_tasks import run_evaluation

    try:
        await run_evaluation(run_id)
    except Exception:
        log.exception("inline_evaluation_failed", run_id=str(run_id))


def dispatch_ingestion(document_id: uuid.UUID, background: BackgroundTasks, force: bool = False) -> str | None:
    if get_settings().celery_task_always_eager:
        background.add_task(_run_ingestion_inline, document_id, force)
        return None
    from app.ingestion.tasks import ingest_document

    return ingest_document.delay(str(document_id), force).id


def dispatch_evaluation(run_id: uuid.UUID, background: BackgroundTasks) -> str | None:
    if get_settings().celery_task_always_eager:
        background.add_task(_run_evaluation_inline, run_id)
        return None
    from app.tasks.evaluation_tasks import evaluate_run

    return evaluate_run.delay(str(run_id)).id
