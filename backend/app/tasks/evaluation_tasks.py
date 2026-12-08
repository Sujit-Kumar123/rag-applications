"""Evaluation runs as background jobs."""

from __future__ import annotations

import asyncio
import uuid

from app.database import standalone_session
from app.services.evaluation_service import EvaluationService
from app.tasks.celery_app import celery_app


async def run_evaluation(run_id: uuid.UUID) -> str:
    async with standalone_session() as session:
        run = await EvaluationService(session).execute_run(run_id)
        return run.status


@celery_app.task(name="app.tasks.evaluation_tasks.evaluate_run")
def evaluate_run(run_id: str) -> str:
    return asyncio.run(run_evaluation(uuid.UUID(run_id)))
