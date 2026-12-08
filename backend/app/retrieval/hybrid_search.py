"""Hybrid retrieval: (multi-query) vector + BM25, merged with Reciprocal Rank Fusion."""

from __future__ import annotations

import uuid

from app.config import get_settings
from app.retrieval.keyword_search import KeywordSearch
from app.retrieval.vector_search import VectorSearch
from app.schemas.rag import RetrievedChunk, SearchFilters


def reciprocal_rank_fusion(ranked_lists: list[list[RetrievedChunk]], k: int = 60) -> list[RetrievedChunk]:
    """RRF: score(d) = Σ 1 / (k + rank_i(d)). Keeps the best raw scores seen."""
    fused: dict[uuid.UUID, RetrievedChunk] = {}
    scores: dict[uuid.UUID, float] = {}
    for ranked in ranked_lists:
        for rank, chunk in enumerate(ranked, start=1):
            cid = chunk.chunk_id
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
            if cid not in fused:
                fused[cid] = chunk.model_copy()
            else:
                existing = fused[cid]
                if chunk.vector_score is not None:
                    existing.vector_score = max(existing.vector_score or float("-inf"), chunk.vector_score)
                if chunk.keyword_score is not None:
                    existing.keyword_score = max(existing.keyword_score or float("-inf"), chunk.keyword_score)
    out = []
    for cid, chunk in fused.items():
        chunk.fused_score = round(scores[cid], 6)
        out.append(chunk)
    out.sort(key=lambda c: c.fused_score or 0.0, reverse=True)
    return out


class HybridSearch:
    def __init__(self, vector: VectorSearch, keyword: KeywordSearch) -> None:
        self.vector = vector
        self.keyword = keyword
        self.settings = get_settings()

    async def search(
        self,
        workspace_id: uuid.UUID,
        queries: list[str],
        filters: SearchFilters | None = None,
        top_k: int | None = None,
        mode: str = "hybrid",
    ) -> list[RetrievedChunk]:
        lists: list[list[RetrievedChunk]] = []
        # Note: one AsyncSession cannot run concurrent statements, so queries run sequentially.
        for q in dict.fromkeys(q.strip() for q in queries if q.strip()):
            if mode in ("hybrid", "vector"):
                lists.append(await self.vector.search(workspace_id, q, self.settings.vector_top_k, filters))
            if mode in ("hybrid", "keyword"):
                lists.append(await self.keyword.search(workspace_id, q, self.settings.keyword_top_k, filters))
        fused = reciprocal_rank_fusion(lists, k=self.settings.rrf_k)
        return fused[:top_k] if top_k else fused
