from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.auth.dependencies import DbSession, WorkspaceViewer, rate_limit_chat
from app.config import get_settings
from app.generation.prompts import source_label
from app.models import (
    ClaimEvidence,
    Document,
    DocumentChunk,
    DocumentStatus,
    GeneratedClaim,
    VerificationResult,
)
from app.retrieval.base import base_chunk_select, row_to_chunk
from app.retrieval.reranker import get_reranker
from app.schemas.api import VerificationOut, VerifyRequest
from app.schemas.rag import ClaimEvidenceOut, ClaimStatus, ConfidenceLevel, VerifiedClaim
from app.services.container import build_hybrid_search, build_verifier
from app.utils.errors import NotFoundError
from app.verification.service import assess_confidence

router = APIRouter(prefix="/verification", tags=["verification"])


def _to_out(record: VerificationResult, claims: list[VerifiedClaim]) -> VerificationOut:
    return VerificationOut(
        id=record.id,
        question=record.question,
        answer=record.answer,
        faithfulness_score=record.faithfulness_score,
        is_grounded=record.is_grounded,
        status=record.status,
        confidence=ConfidenceLevel(record.confidence),
        needs_human_review=record.needs_human_review,
        verifier_model=record.verifier_model,
        claims=claims,
        details=record.details or {},
        created_at=record.created_at,
    )


@router.post("/verify", response_model=VerificationOut, dependencies=[Depends(rate_limit_chat)])
async def verify(body: VerifyRequest, ctx: WorkspaceViewer, session: DbSession) -> VerificationOut:
    """Independently verify an arbitrary answer against workspace evidence."""
    settings = get_settings()
    if body.chunk_ids:
        rows = (
            await session.execute(
                base_chunk_select().where(
                    DocumentChunk.id.in_(body.chunk_ids),
                    DocumentChunk.workspace_id == ctx.workspace_id,
                    Document.status == DocumentStatus.INDEXED,
                )
            )
        ).all()
        chunks = [row_to_chunk(r) for r in rows]
    else:
        retrieved = await build_hybrid_search(session).search(ctx.workspace_id, [body.question, body.answer])
        chunks = await get_reranker().rerank(body.question, retrieved[:40], settings.rerank_top_n)
    sources = {source_label(i): c for i, c in enumerate(chunks)}
    verifier = build_verifier()
    outcome = await verifier.verify(body.answer, sources)
    confidence, status, grounded = assess_confidence(
        has_evidence=bool(sources),
        answerable="yes",
        outcome=outcome,
        conflicts=[],
        top_relevance=max((c.relevance for c in chunks), default=1.0),
    )
    record = VerificationResult(
        workspace_id=ctx.workspace_id,
        question=body.question,
        answer=body.answer,
        faithfulness_score=outcome.faithfulness,
        is_grounded=grounded,
        status=status.value,
        confidence=confidence.value,
        regenerations=0,
        needs_human_review=False,
        verifier_model=verifier.model_name,
        details={
            "source": "api",
            "fabricated_citations": outcome.citations.fabricated_ids,
            "evidence_chunks": [str(c.chunk_id) for c in chunks],
        },
    )
    session.add(record)
    await session.flush()
    for claim in outcome.claims:
        gc = GeneratedClaim(
            verification_id=record.id, claim_text=claim.claim, status=claim.status.value, reasoning=claim.reasoning
        )
        session.add(gc)
        await session.flush()
        for ev in claim.evidence:
            session.add(
                ClaimEvidence(
                    claim_id=gc.id,
                    chunk_id=ev.chunk_id,
                    document_id=ev.document_id,
                    page_number=ev.page_number,
                    evidence_text=ev.evidence,
                    relation=ev.relation,
                    quote_verified=ev.quote_verified,
                )
            )
    await session.commit()
    await session.refresh(record)
    return _to_out(record, outcome.claims)


@router.get("/{verification_id}", response_model=VerificationOut)
async def get_verification(verification_id: uuid.UUID, ctx: WorkspaceViewer, session: DbSession) -> VerificationOut:
    record = await session.scalar(
        select(VerificationResult)
        .options(selectinload(VerificationResult.claims).selectinload(GeneratedClaim.evidence))
        .where(VerificationResult.id == verification_id, VerificationResult.workspace_id == ctx.workspace_id)
    )
    if record is None:
        raise NotFoundError("Verification result not found")
    doc_names: dict[uuid.UUID, str] = {}
    doc_ids = {ev.document_id for c in record.claims for ev in c.evidence if ev.document_id}
    if doc_ids:
        rows = await session.execute(select(Document.id, Document.filename).where(Document.id.in_(doc_ids)))
        doc_names = {r.id: r.filename for r in rows}
    claims = [
        VerifiedClaim(
            claim=c.claim_text,
            status=ClaimStatus(c.status),
            supported=c.status == ClaimStatus.SUPPORTED,
            reasoning=c.reasoning,
            evidence=[
                ClaimEvidenceOut(
                    source_id="",
                    document_id=ev.document_id or uuid.UUID(int=0),
                    chunk_id=ev.chunk_id or uuid.UUID(int=0),
                    filename=doc_names.get(ev.document_id, "(deleted document)") if ev.document_id else "(deleted)",
                    page_number=ev.page_number,
                    evidence=ev.evidence_text,
                    relation=ev.relation,
                    quote_verified=ev.quote_verified,
                )
                for ev in c.evidence
            ],
        )
        for c in record.claims
    ]
    return _to_out(record, claims)
