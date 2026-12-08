"""Asynchronous ingestion tasks (Celery) with a per-document Redis lock."""

from __future__ import annotations

import asyncio
import uuid

import redis

from app.config import get_settings
from app.database import standalone_session
from app.services.ingestion_service import IngestionService
from app.tasks.celery_app import celery_app
from app.utils.logging import get_logger

log = get_logger(__name__)


async def run_ingestion(document_id: uuid.UUID, force: bool = False) -> str:
    async with standalone_session() as session:
        doc = await IngestionService(session).ingest(document_id, force=force)
        return doc.status


@celery_app.task(
    name="app.ingestion.tasks.ingest_document",
    bind=True,
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def ingest_document(self, document_id: str, force: bool = False) -> str:
    settings = get_settings()
    client = redis.Redis.from_url(settings.redis_url)
    lock = client.lock(f"lock:ingest:{document_id}", timeout=60 * 60, blocking=False)
    if not lock.acquire(blocking=False):
        log.info("ingest_already_running", document_id=document_id)
        return "locked"
    try:
        return asyncio.run(run_ingestion(uuid.UUID(document_id), force=force))
    finally:
        try:
            lock.release()
        except redis.exceptions.LockError:
            pass
