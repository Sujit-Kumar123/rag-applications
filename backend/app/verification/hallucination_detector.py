"""Entailment checking of claims against evidence + faithfulness scoring.

The verifier LLM labels each claim and must quote evidence verbatim. Every
quote is then checked against the real chunk text; labels that rely on quotes
that cannot be found are downgraded. A numeric-consistency guard also
downgrades "supported" claims whose numbers do not appear in the evidence.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field

from app.config import get_settings
from app.generation.llm_base import LLMMessage, LLMProvider
from app.generation.prompts import VERIFICATION_SYSTEM, _escape
from app.schemas.rag import ClaimEvidenceOut, ClaimStatus, RetrievedChunk, VerifiedClaim
from app.utils.text import quote_match_ratio
from app.verification.claim_extractor import ExtractedClaim
from app.verification.evidence_matcher import EvidenceCandidate

_NUMBER = re.compile(r"(?<![\w.])\d+(?:[.,]\d+)*%?")
BATCH_SIZE = 8


class JudgedQuote(BaseModel):
    source_id: str
    quote: str


class JudgedClaim(BaseModel):
    claim_index: int
    label: Literal["supported", "partially_supported", "unsupported", "contradicted"]
    reasoning: str
    evidence_quotes: list[JudgedQuote] = Field(default_factory=list)


class Judgement(BaseModel):
    verdicts: list[JudgedClaim]


def faithfulness_score(claims: list[VerifiedClaim]) -> float:
    """(supported + 0.5 · partially_supported) / total. 1.0 when there are no claims."""
    if not claims:
        return 1.0
    total = 0.0
    for c in claims:
        if c.status == ClaimStatus.SUPPORTED:
            total += 1.0
        elif c.status == ClaimStatus.PARTIALLY_SUPPORTED:
            total += 0.5
    return round(total / len(claims), 4)


def _numbers(text: str) -> set[str]:
    return {n.replace(",", "") for n in _NUMBER.findall(text)}


class HallucinationDetector:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm
        self.settings = get_settings()

    async def verify(
        self,
        claims: list[ExtractedClaim],
        evidence: list[list[EvidenceCandidate]],
    ) -> list[VerifiedClaim]:
        verified: list[VerifiedClaim] = []
        for start in range(0, len(claims), BATCH_SIZE):
            batch = claims[start : start + BATCH_SIZE]
            batch_evidence = evidence[start : start + BATCH_SIZE]
            verified.extend(await self._verify_batch(batch, batch_evidence))
        return verified

    async def _verify_batch(
        self, claims: list[ExtractedClaim], evidence: list[list[EvidenceCandidate]]
    ) -> list[VerifiedClaim]:
        blocks = []
        for i, (claim, cands) in enumerate(zip(claims, evidence, strict=True)):
            passages = (
                "\n".join(
                    f'<passage source_id="{c.source_id}" document="{_escape(c.chunk.filename)}" '
                    f'page="{c.chunk.page_start or "n/a"}">\n{_escape(c.chunk.content)}\n</passage>'
                    for c in cands
                )
                or "<passage>(no evidence)</passage>"
            )
            blocks.append(
                f'<item claim_index="{i}">\n<claim>{_escape(claim.text)}</claim>\n'
                f"<evidence>\n{passages}\n</evidence>\n</item>"
            )
        judgement = await self.llm.complete_structured(
            VERIFICATION_SYSTEM,
            [LLMMessage("user", "Judge every item.\n\n" + "\n\n".join(blocks))],
            Judgement,
            max_tokens=6000,
            purpose="verification",
        )
        by_index = {v.claim_index: v for v in judgement.verdicts}
        out: list[VerifiedClaim] = []
        for i, (claim, cands) in enumerate(zip(claims, evidence, strict=True)):
            verdict = by_index.get(i)
            out.append(self._finalise(claim, cands, verdict))
        return out

    def _finalise(
        self,
        claim: ExtractedClaim,
        cands: list[EvidenceCandidate],
        verdict: JudgedClaim | None,
    ) -> VerifiedClaim:
        if verdict is None:
            return VerifiedClaim(
                claim=claim.text,
                status=ClaimStatus.UNSUPPORTED,
                supported=False,
                reasoning="Verifier returned no verdict for this claim.",
                cited_sources=claim.cited_sources,
            )
        by_label = {c.source_id: c.chunk for c in cands}
        evidence_out: list[ClaimEvidenceOut] = []
        for q in verdict.evidence_quotes:
            chunk: RetrievedChunk | None = by_label.get(q.source_id)
            if chunk is None or not q.quote.strip():
                continue
            ratio = quote_match_ratio(q.quote, chunk.content)
            evidence_out.append(
                ClaimEvidenceOut(
                    source_id=q.source_id,
                    document_id=chunk.document_id,
                    chunk_id=chunk.chunk_id,
                    filename=chunk.filename,
                    page_number=chunk.page_start,
                    evidence=q.quote.strip(),
                    relation="contradicts" if verdict.label == "contradicted" else "supports",
                    quote_verified=ratio >= self.settings.evidence_quote_min_ratio,
                )
            )
        status = ClaimStatus(verdict.label)
        reasoning = verdict.reasoning
        verified_quotes = [e for e in evidence_out if e.quote_verified]

        if status in (ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED, ClaimStatus.CONTRADICTED):
            if not verified_quotes:
                status = ClaimStatus.UNSUPPORTED
                reasoning = (
                    f"{reasoning} [Downgraded: the verifier's evidence quotes could not be found "
                    "verbatim in the source documents.]"
                )
        if status == ClaimStatus.SUPPORTED:
            evidence_text = " ".join(e.evidence for e in verified_quotes)
            missing = _numbers(claim.text) - _numbers(evidence_text)
            if missing:
                status = ClaimStatus.PARTIALLY_SUPPORTED
                reasoning = (
                    f"{reasoning} [Downgraded: number(s) {sorted(missing)} do not appear in the quoted evidence.]"
                )
        return VerifiedClaim(
            claim=claim.text,
            status=status,
            supported=status == ClaimStatus.SUPPORTED,
            reasoning=reasoning,
            evidence=evidence_out,
            cited_sources=claim.cited_sources,
        )
