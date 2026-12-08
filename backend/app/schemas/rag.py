"""Core RAG domain schemas shared by retrieval, generation, verification and API."""

from __future__ import annotations

import uuid
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class ConfidenceLevel(StrEnum):
    HIGH = "high"
    LOW = "low"
    NONE = "none"


class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    PARTIALLY_SUPPORTED = "partially_supported"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"
    CONFLICTING_SOURCES = "conflicting_sources"
    REJECTED = "rejected"


class ClaimStatus(StrEnum):
    SUPPORTED = "supported"
    PARTIALLY_SUPPORTED = "partially_supported"
    UNSUPPORTED = "unsupported"
    CONTRADICTED = "contradicted"


class RetrievedChunk(BaseModel):
    """A chunk flowing through the retrieval pipeline with all provenance."""

    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    content: str
    page_start: int | None = None
    page_end: int | None = None
    section_title: str | None = None
    chunk_index: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)
    document_priority: int = 0
    document_version: str | None = None
    vector_score: float | None = None
    keyword_score: float | None = None
    fused_score: float | None = None
    rerank_score: float | None = None
    compressed_content: str | None = None

    @property
    def text(self) -> str:
        return self.compressed_content or self.content

    @property
    def relevance(self) -> float:
        """Best available relevance signal (cross-encoder > dense similarity). Not a probability."""
        if self.rerank_score is not None:
            return self.rerank_score
        return self.vector_score or 0.0


class SearchFilters(BaseModel):
    document_ids: list[uuid.UUID] | None = None
    metadata: dict[str, Any] | None = Field(None, description="JSONB containment filter applied to chunk metadata")
    filenames: list[str] | None = None


class Citation(BaseModel):
    source_id: str = Field(description="Context label, e.g. S1")
    document_id: uuid.UUID
    chunk_id: uuid.UUID
    filename: str
    page_number: int | None = None
    section_title: str | None = None
    snippet: str


class ClaimEvidenceOut(BaseModel):
    source_id: str
    document_id: uuid.UUID
    chunk_id: uuid.UUID
    filename: str
    page_number: int | None = None
    evidence: str
    relation: str = "supports"
    quote_verified: bool = False


class VerifiedClaim(BaseModel):
    claim: str
    status: ClaimStatus
    supported: bool
    reasoning: str | None = None
    evidence: list[ClaimEvidenceOut] = Field(default_factory=list)
    cited_sources: list[str] = Field(default_factory=list)
    citation_valid: bool = True

    # Convenience fields matching the documented response shape.
    @property
    def source_document(self) -> str | None:
        return self.evidence[0].filename if self.evidence else None


class ConflictSide(BaseModel):
    source_id: str
    document_id: uuid.UUID
    filename: str
    page_number: int | None = None
    statement: str


class Conflict(BaseModel):
    topic: str
    explanation: str
    sides: list[ConflictSide]
    resolved: bool = False
    resolution: str | None = None


class RAGResponse(BaseModel):
    answer: str
    confidence: ConfidenceLevel
    verification_status: VerificationStatus
    faithfulness_score: float
    is_grounded: bool
    claims: list[VerifiedClaim] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    clarification_question: str | None = None
    needs_human_review: bool = False
    regenerations: int = 0
    transformed_queries: list[str] = Field(default_factory=list)
    verification_id: uuid.UUID | None = None
    conversation_id: uuid.UUID | None = None
    message_id: uuid.UUID | None = None
    cached: bool = False
    timings_ms: dict[str, int] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)
