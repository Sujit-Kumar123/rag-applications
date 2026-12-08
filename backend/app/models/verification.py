from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Boolean, Float, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base
from app.models.base import CreatedAt, UUIDPk


class VerificationResult(UUIDPk, CreatedAt, Base):
    __tablename__ = "verification_results"

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True
    )
    message_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("messages.id", ondelete="SET NULL"), index=True
    )
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    faithfulness_score: Mapped[float] = mapped_column(Float)
    is_grounded: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[str] = mapped_column(String(40), index=True)
    confidence: Mapped[str] = mapped_column(String(20))
    regenerations: Mapped[int] = mapped_column(Integer, default=0)
    needs_human_review: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    verifier_model: Mapped[str] = mapped_column(String(256))
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)

    claims: Mapped[list[GeneratedClaim]] = relationship(
        back_populates="verification", cascade="all, delete-orphan", passive_deletes=True
    )


class GeneratedClaim(UUIDPk, CreatedAt, Base):
    __tablename__ = "generated_claims"

    verification_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("verification_results.id", ondelete="CASCADE"), index=True
    )
    claim_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32))  # supported|partially_supported|unsupported|contradicted
    reasoning: Mapped[str | None] = mapped_column(Text)

    verification: Mapped[VerificationResult] = relationship(back_populates="claims")
    evidence: Mapped[list[ClaimEvidence]] = relationship(
        back_populates="claim", cascade="all, delete-orphan", passive_deletes=True
    )


class ClaimEvidence(UUIDPk, CreatedAt, Base):
    __tablename__ = "claim_evidence"

    claim_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("generated_claims.id", ondelete="CASCADE"), index=True
    )
    chunk_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("document_chunks.id", ondelete="SET NULL")
    )
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="SET NULL")
    )
    page_number: Mapped[int | None] = mapped_column(Integer)
    evidence_text: Mapped[str] = mapped_column(Text)
    relation: Mapped[str] = mapped_column(String(20))  # supports | contradicts
    quote_verified: Mapped[bool] = mapped_column(Boolean, default=False)

    claim: Mapped[GeneratedClaim] = relationship(back_populates="evidence")
