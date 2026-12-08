"""Evidence matching: find the most relevant context passages for each claim."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from app.ingestion.embeddings.providers import EmbeddingProvider
from app.schemas.rag import RetrievedChunk
from app.utils.text import split_sentences, tokenize
from app.verification.claim_extractor import ExtractedClaim


@dataclass
class EvidenceCandidate:
    source_id: str
    chunk: RetrievedChunk
    score: float


def _norm(m: np.ndarray) -> np.ndarray:
    return m / np.clip(np.linalg.norm(m, axis=-1, keepdims=True), 1e-9, None)


class EvidenceMatcher:
    def __init__(self, embedder: EmbeddingProvider, per_claim: int = 4) -> None:
        self.embedder = embedder
        self.per_claim = per_claim

    async def match(
        self, claims: list[ExtractedClaim], sources: dict[str, RetrievedChunk]
    ) -> list[list[EvidenceCandidate]]:
        if not claims or not sources:
            return [[] for _ in claims]
        labels = list(sources.keys())
        # Sentence-level index across all source chunks (full, uncompressed text).
        sent_label: list[str] = []
        sent_text: list[str] = []
        for label in labels:
            for s in split_sentences(sources[label].content) or [sources[label].content]:
                sent_label.append(label)
                sent_text.append(s)
        claim_vecs = _norm(np.array(await self.embedder.embed_documents([c.text for c in claims])))
        sent_vecs = _norm(np.array(await self.embedder.embed_documents(sent_text)))
        sims = claim_vecs @ sent_vecs.T  # [claims, sentences]

        results: list[list[EvidenceCandidate]] = []
        for ci, claim in enumerate(claims):
            claim_tokens = set(tokenize(claim.text))
            best_by_label: dict[str, float] = {}
            for si, label in enumerate(sent_label):
                lexical = (
                    len(claim_tokens & set(tokenize(sent_text[si]))) / max(1, len(claim_tokens))
                    if claim_tokens
                    else 0.0
                )
                score = 0.75 * float(sims[ci, si]) + 0.25 * lexical
                best_by_label[label] = max(best_by_label.get(label, -1.0), score)
            ranked = sorted(best_by_label.items(), key=lambda kv: kv[1], reverse=True)
            chosen = [label for label, _ in ranked[: self.per_claim]]
            # Always include the sources the answer cited for this claim, so their
            # validity can be judged.
            for cited in claim.cited_sources:
                if cited in sources and cited not in chosen:
                    chosen.append(cited)
            results.append(
                [EvidenceCandidate(label, sources[label], best_by_label.get(label, 0.0)) for label in chosen]
            )
        return results
