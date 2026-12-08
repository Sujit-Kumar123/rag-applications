from __future__ import annotations

import time

from fastapi import APIRouter, Depends

from app.auth.dependencies import DbSession, WorkspaceViewer, rate_limit_default
from app.config import get_settings
from app.models import Document, DocumentChunk, DocumentStatus
from app.retrieval.base import base_chunk_select, row_to_chunk
from app.retrieval.reranker import get_reranker
from app.schemas.api import RerankRequest, SearchRequest, SearchResponse
from app.services.container import build_hybrid_search

router = APIRouter(prefix="/retrieval", tags=["retrieval"], dependencies=[Depends(rate_limit_default)])


@router.post("/search", response_model=SearchResponse)
async def search(body: SearchRequest, ctx: WorkspaceViewer, session: DbSession) -> SearchResponse:
    start = time.perf_counter()
    hybrid = build_hybrid_search(session)
    results = await hybrid.search(ctx.workspace_id, [body.query], body.filters, mode=body.mode)
    if body.rerank and results:
        candidates = results[: get_settings().vector_top_k + get_settings().keyword_top_k]
        results = await get_reranker().rerank(body.query, candidates, body.top_k)
    return SearchResponse(
        query=body.query,
        results=results[: body.top_k],
        latency_ms=int((time.perf_counter() - start) * 1000),
    )


@router.post("/rerank", response_model=SearchResponse)
async def rerank(body: RerankRequest, ctx: WorkspaceViewer, session: DbSession) -> SearchResponse:
    start = time.perf_counter()
    stmt = base_chunk_select().where(
        DocumentChunk.id.in_(body.chunk_ids),
        DocumentChunk.workspace_id == ctx.workspace_id,  # chunks of other workspaces are silently excluded
        Document.status == DocumentStatus.INDEXED,
    )
    rows = (await session.execute(stmt)).all()
    chunks = [row_to_chunk(r) for r in rows]
    ranked = await get_reranker().rerank(body.query, chunks, body.top_n)
    return SearchResponse(query=body.query, results=ranked, latency_ms=int((time.perf_counter() - start) * 1000))
