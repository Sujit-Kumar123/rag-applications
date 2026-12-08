"""Contextual compression: keep only query-relevant, non-redundant sentences.

Provenance (chunk id, document, pages, section) is untouched; only
``compressed_content`` is set. The full chunk text is still used for evidence
verification.
"""

from __future__ import annotations

import numpy as np

from app.config import get_settings
from app.ingestion.embeddings.providers import EmbeddingProvider
from app.schemas.rag import RetrievedChunk
from app.utils.text import split_sentences


def _normalise(m: np.ndarray) -> np.ndarray:
    return m / np.clip(np.linalg.norm(m, axis=-1, keepdims=True), 1e-9, None)


class ContextualCompressor:
    def __init__(self, embedder: EmbeddingProvider) -> None:
        self.embedder = embedder
        self.settings = get_settings()

    async def compress(self, query: str, chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
        if not chunks:
            return []
        per_chunk = [split_sentences(c.content) for c in chunks]
        flat = [s for sents in per_chunk for s in sents]
        if not flat:
            return chunks
        q = _normalise(np.array(await self.embedder.embed_query(query)))
        vecs = _normalise(np.array(await self.embedder.embed_documents(flat)))
        sims = vecs @ q

        out: list[RetrievedChunk] = []
        kept_vecs: list[np.ndarray] = []
        offset = 0
        threshold = self.settings.compression_min_similarity
        for chunk, sents in zip(chunks, per_chunk, strict=True):
            n = len(sents)
            chunk_sims = sims[offset : offset + n]
            chunk_vecs = vecs[offset : offset + n]
            offset += n
            c = chunk.model_copy()
            if n <= 3:
                out.append(c)  # already compact; keep intact
                kept_vecs.extend(chunk_vecs)
                continue
            best = int(np.argmax(chunk_sims))
            keep = {i for i in range(n) if chunk_sims[i] >= threshold} | {best}
            # Include immediate neighbours of kept sentences for local context.
            keep |= {j for i in list(keep) for j in (i - 1, i + 1) if 0 <= j < n and chunk_sims[j] >= threshold * 0.8}
            ranked = sorted(keep, key=lambda i: -chunk_sims[i])[: self.settings.compression_max_sentences]
            selected: list[int] = []
            for i in sorted(ranked):
                v = chunk_vecs[i]
                if kept_vecs and max(float(v @ k) for k in kept_vecs) > 0.97:
                    continue  # redundant with a sentence already kept from another chunk
                selected.append(i)
                kept_vecs.append(v)
            if not selected:
                selected = [best]
            if len(selected) < n:
                pieces: list[str] = []
                prev = -2
                for i in selected:
                    if prev >= 0 and i != prev + 1:
                        pieces.append("…")
                    pieces.append(sents[i])
                    prev = i
                c.compressed_content = " ".join(pieces)
            out.append(c)
        return out
