"""LangGraph state and per-run dependencies."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, TypedDict

from app.generation.answer_generator import AnswerGenerator, DraftAnswer
from app.retrieval.base import Reranker
from app.retrieval.compression import ContextualCompressor
from app.retrieval.hybrid_search import HybridSearch
from app.retrieval.query_rewriter import QueryRewriter
from app.schemas.rag import Conflict, RAGResponse, RetrievedChunk, SearchFilters, VerifiedClaim
from app.verification.claim_extractor import ExtractedClaim
from app.verification.contradiction_detector import ContradictionDetector
from app.verification.service import AnswerVerifier, VerificationOutcome

EventCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


@dataclass
class RAGDependencies:
    """Services used by graph nodes, injected per run via ``config['configurable']``."""

    search: HybridSearch
    reranker: Reranker
    compressor: ContextualCompressor | None
    rewriter: QueryRewriter
    generator: AnswerGenerator
    verifier: AnswerVerifier
    contradiction: ContradictionDetector | None
    on_event: EventCallback | None = None

    async def emit(self, stage: str, message: str) -> None:
        if self.on_event is not None:
            await self.on_event("stage", {"stage": stage, "message": message})


class RAGState(TypedDict, total=False):
    # Inputs
    question: str
    history: list[dict[str, str]]
    workspace_id: uuid.UUID
    filters: SearchFilters | None
    # Query analysis / transformation
    query_flags: list[str]
    standalone_question: str
    search_queries: list[str]
    is_ambiguous: bool
    rewrite_attempts: int
    # Retrieval
    retrieved: list[RetrievedChunk]
    context: list[RetrievedChunk]
    context_decision: str  # sufficient | weak | none
    top_relevance: float
    # Generation
    draft: DraftAnswer | None
    regenerations: int
    feedback: str | None
    conflicts: list[Conflict]
    # Verification
    claims: list[ExtractedClaim]
    verified_claims: list[VerifiedClaim]
    outcome: VerificationOutcome | None
    verification_decision: str  # pass | regenerate | review | skip
    needs_human_review: bool
    # Output
    response: RAGResponse
    timings: dict[str, int]
