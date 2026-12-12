"""Load the embedding and reranker models at startup instead of on the first query.

The models load lazily, so without this the first question after each start
pays the full load (tens of seconds on CPU). Loading runs as a background
task so the server comes up immediately. ``/health/ready`` reports ``loading``
(HTTP 503) until it finishes, which keeps orchestrators from routing traffic
to a cold instance.
"""

from __future__ import annotations

import asyncio
import time

from app.config import get_settings
from app.ingestion.embeddings.providers import get_embedding_provider
from app.retrieval.reranker import get_reranker
from app.utils.logging import get_logger

log = get_logger(__name__)

# "disabled" | "pending" | "loading" | "ok" | "error: <reason>"
status: str = "disabled"


async def warm_models() -> None:
    global status
    status = "loading"
    start = time.perf_counter()
    try:
        await get_embedding_provider().embed_query("warm-up")
        reranker = get_reranker()
        score_pairs = getattr(reranker, "score_pairs", None)
        if score_pairs is not None:
            await asyncio.to_thread(score_pairs, [("warm-up", "warm-up")])
    except Exception as exc:  # report through readiness; queries would fail the same way
        status = f"error: {type(exc).__name__}: {str(exc)[:200]}"
        log.error("model_warmup_failed", error=str(exc)[:500])
        return
    status = "ok"
    log.info("model_warmup_done", seconds=round(time.perf_counter() - start, 1))


def start_warmup() -> asyncio.Task[None] | None:
    global status
    if not get_settings().preload_models:
        status = "disabled"
        return None
    status = "pending"
    return asyncio.create_task(warm_models())
