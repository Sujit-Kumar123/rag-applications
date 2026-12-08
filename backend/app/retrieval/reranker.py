"""Cross-encoder reranking (e.g. BAAI/bge-reranker-base)."""

from __future__ import annotations

import asyncio
import math
import threading
from functools import lru_cache
from typing import Any

from app.config import RerankerProviderName, get_settings
from app.retrieval.base import Reranker
from app.schemas.rag import RetrievedChunk
from app.utils.errors import ProviderConfigurationError
from app.utils.logging import get_logger

log = get_logger(__name__)


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


class CrossEncoderReranker(Reranker):
    """Scores (query, passage) pairs jointly. Output is squashed to (0, 1) with a
    sigmoid for thresholding; it is a relevance score, not a calibrated probability."""

    _lock = threading.Lock()

    def __init__(self, model_name: str | None = None) -> None:
        settings = get_settings()
        self.settings = settings
        self.model_name = model_name or settings.reranker_model
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    try:
                        from sentence_transformers import CrossEncoder
                    except ImportError as exc:
                        raise ProviderConfigurationError(
                            "sentence-transformers is not installed (pip install -r requirements-ml.txt)"
                        ) from exc
                    cache = str(self.settings.model_cache_dir) if self.settings.model_cache_dir else None
                    log.info("loading_reranker", model=self.model_name)
                    self._model = CrossEncoder(self.model_name, device=self.settings.model_device, cache_folder=cache)
        return self._model

    def score_pairs(self, pairs: list[tuple[str, str]]) -> list[float]:
        if not pairs:
            return []
        model = self._load()
        # Raw logits (identity activation) → explicit sigmoid, independent of library defaults.
        import torch

        raw = model.predict(
            pairs,
            batch_size=self.settings.reranker_batch_size,
            show_progress_bar=False,
            activation_fn=torch.nn.Identity(),
        )
        return [_sigmoid(float(s)) for s in raw]

    async def rerank(self, query: str, chunks: list[RetrievedChunk], top_n: int) -> list[RetrievedChunk]:
        if not chunks:
            return []
        pairs = [(query, c.content) for c in chunks]
        scores = await asyncio.to_thread(self.score_pairs, pairs)
        out = []
        for chunk, score in zip(chunks, scores, strict=True):
            c = chunk.model_copy()
            c.rerank_score = round(score, 6)
            out.append(c)
        out.sort(key=lambda c: c.rerank_score or 0.0, reverse=True)
        return out[:top_n]


class PassthroughReranker(Reranker):
    """No reranking: keeps fused order. Relevance thresholds then apply to RRF scores."""

    async def rerank(self, query: str, chunks: list[RetrievedChunk], top_n: int) -> list[RetrievedChunk]:
        return chunks[:top_n]


@lru_cache
def _cached(provider: str, model: str) -> Reranker:
    if RerankerProviderName(provider) == RerankerProviderName.CROSS_ENCODER:
        return CrossEncoderReranker(model)
    return PassthroughReranker()


def get_reranker() -> Reranker:
    s = get_settings()
    return _cached(s.reranker_provider.value, s.reranker_model)
