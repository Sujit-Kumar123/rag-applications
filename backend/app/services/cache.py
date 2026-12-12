"""Workspace-isolated Redis cache for RAG answers.

Keys embed the workspace id and the workspace ``corpus_version`` (bumped on
every ingest/delete), so cached answers are never shared across workspaces and
are invalidated automatically when the corpus changes. Authorization is
checked *before* any cache lookup.
"""

from __future__ import annotations

import hashlib
import json
import uuid

from app.config import get_settings
from app.schemas.rag import RAGResponse, SearchFilters
from app.utils.logging import get_logger
from app.utils.redis_client import get_redis

log = get_logger(__name__)


def cache_key(
    workspace_id: uuid.UUID,
    corpus_version: int,
    question: str,
    history: list[dict[str, str]],
    filters: SearchFilters | None,
) -> str:
    settings = get_settings()
    material = json.dumps(
        {
            "q": " ".join(question.lower().split()),
            "h": history[-6:],
            "f": filters.model_dump(mode="json") if filters else None,
            "m": [
                settings.llm_provider,
                settings.llm_model,
                settings.llm_fallbacks,
                settings.embedding_model,
                settings.reranker_model,
            ],
        },
        sort_keys=True,
    )
    digest = hashlib.sha256(material.encode()).hexdigest()
    return f"rag:{workspace_id}:v{corpus_version}:{digest}"


async def get_cached(key: str) -> RAGResponse | None:
    try:
        raw = await get_redis().get(key)
    except Exception as exc:  # cache is best-effort
        log.warning("cache_get_failed", error=str(exc))
        return None
    if not raw:
        return None
    try:
        return RAGResponse.model_validate_json(raw)
    except ValueError:
        return None


async def set_cached(key: str, response: RAGResponse) -> None:
    payload = response.model_copy(update={"conversation_id": None, "message_id": None, "cached": False})
    try:
        await get_redis().set(key, payload.model_dump_json(), ex=get_settings().cache_ttl_seconds)
    except Exception as exc:
        log.warning("cache_set_failed", error=str(exc))
