"""Dense retrieval with pgvector (cosine / L2 / inner product)."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import DistanceMetric, get_settings
from app.ingestion.embeddings.providers import EmbeddingProvider
from app.models import DocumentChunk, Embedding
from app.retrieval.base import Retriever, apply_scope, base_chunk_select, row_to_chunk
from app.schemas.rag import RetrievedChunk, SearchFilters


class VectorSearch(Retriever):
    def __init__(
        self,
        session: AsyncSession,
        embedder: EmbeddingProvider,
        metric: DistanceMetric | None = None,
    ) -> None:
        self.session = session
        self.embedder = embedder
        self.metric = metric or get_settings().distance_metric

    async def search(
        self,
        workspace_id: uuid.UUID,
        query: str,
        top_k: int,
        filters: SearchFilters | None = None,
        query_vector: list[float] | None = None,
    ) -> list[RetrievedChunk]:
        vector = query_vector or await self.embedder.embed_query(query)
        col = Embedding.embedding
        match self.metric:
            case DistanceMetric.COSINE:
                distance = col.cosine_distance(vector)
            case DistanceMetric.L2:
                distance = col.l2_distance(vector)
            case DistanceMetric.INNER_PRODUCT:
                distance = col.max_inner_product(vector)  # negative inner product
        stmt = base_chunk_select(distance.label("distance")).join(Embedding, Embedding.chunk_id == DocumentChunk.id)
        stmt = apply_scope(stmt, workspace_id, filters)
        stmt = stmt.where(Embedding.workspace_id == workspace_id).order_by(distance).limit(top_k)
        rows = (await self.session.execute(stmt)).all()
        return [row_to_chunk(r, vector_score=self._similarity(float(r.distance))) for r in rows]

    def _similarity(self, distance: float) -> float:
        match self.metric:
            case DistanceMetric.COSINE:
                return 1.0 - distance
            case DistanceMetric.L2:
                return 1.0 / (1.0 + distance)
            case DistanceMetric.INNER_PRODUCT:
                return -distance
        return -distance
