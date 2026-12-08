"""Answer verification service: claims → evidence → entailment → citations → score.

Also hosts the confidence policy that maps verification results to the
HIGH / LOW / NONE answer states.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from app.config import Settings, get_settings
from app.generation.llm_base import LLMProvider
from app.ingestion.embeddings.providers import EmbeddingProvider
from app.schemas.rag import (
    ClaimStatus,
    ConfidenceLevel,
    Conflict,
    RetrievedChunk,
    VerificationStatus,
    VerifiedClaim,
)
from app.verification.citation_validator import CitationReport, CitationValidator
from app.verification.claim_extractor import ClaimExtractor, ExtractedClaim
from app.verification.evidence_matcher import EvidenceMatcher
from app.verification.hallucination_detector import HallucinationDetector, faithfulness_score


@dataclass
class VerificationOutcome:
    claims: list[VerifiedClaim]
    faithfulness: float
    citations: CitationReport
    extracted: list[ExtractedClaim] = field(default_factory=list)

    @property
    def problem_claims(self) -> list[VerifiedClaim]:
        return [
            c
            for c in self.claims
            if c.status in (ClaimStatus.UNSUPPORTED, ClaimStatus.CONTRADICTED) or not c.citation_valid
        ]

    def passes(self, settings: Settings) -> bool:
        return (
            self.faithfulness >= settings.high_confidence_faithfulness
            and not any(c.status in (ClaimStatus.UNSUPPORTED, ClaimStatus.CONTRADICTED) for c in self.claims)
            and not self.citations.fabricated_ids
        )

    def feedback(self) -> str:
        lines = []
        for c in self.problem_claims:
            reason = c.status.value if c.status != ClaimStatus.SUPPORTED else "citation does not support it"
            lines.append(f'- "{c.claim}" → {reason}. {c.reasoning or ""}'.strip())
        if self.citations.fabricated_ids:
            lines.append(f"- Citations to non-existent sources: {', '.join(self.citations.fabricated_ids)}")
        for claim, cid in self.citations.unsupported_citations:
            lines.append(f'- [{cid}] is cited for "{claim}" but does not contain it')
        return "\n".join(lines) or "- (no specific issues)"


class AnswerVerifier:
    def __init__(self, verifier_llm: LLMProvider, embedder: EmbeddingProvider) -> None:
        self.extractor = ClaimExtractor(verifier_llm)
        self.matcher = EvidenceMatcher(embedder)
        self.detector = HallucinationDetector(verifier_llm)
        self.citations = CitationValidator()
        self.model_name = f"{verifier_llm.name}:{verifier_llm.model}"

    async def extract(self, answer: str, fallback: list[ExtractedClaim] | None = None) -> list[ExtractedClaim]:
        return await self.extractor.extract(answer, fallback)

    async def judge(self, claims: list[ExtractedClaim], sources: dict[str, RetrievedChunk]) -> list[VerifiedClaim]:
        evidence = await self.matcher.match(claims, sources)
        return await self.detector.verify(claims, evidence)

    def validate_citations(
        self, answer: str, claims: list[VerifiedClaim], sources: dict[str, RetrievedChunk]
    ) -> VerificationOutcome:
        report = self.citations.validate(answer, claims, sources)
        return VerificationOutcome(claims=claims, faithfulness=faithfulness_score(claims), citations=report)

    async def verify(
        self,
        answer: str,
        sources: dict[str, RetrievedChunk],
        fallback_claims: list[ExtractedClaim] | None = None,
    ) -> VerificationOutcome:
        extracted = await self.extract(answer, fallback_claims)
        judged = await self.judge(extracted, sources)
        outcome = self.validate_citations(answer, judged, sources)
        outcome.extracted = extracted
        return outcome


def assess_confidence(
    *,
    has_evidence: bool,
    answerable: str,
    outcome: VerificationOutcome | None,
    conflicts: list[Conflict],
    top_relevance: float,
    settings: Settings | None = None,
) -> tuple[ConfidenceLevel, VerificationStatus, bool]:
    """Map evidence + verification to (confidence, status, is_grounded).

    Thresholds are configurable and should be calibrated on the evaluation set;
    neither reranker scores nor LLM judgements are treated as probabilities.
    """
    s = settings or get_settings()
    if not has_evidence or outcome is None:
        return ConfidenceLevel.NONE, VerificationStatus.INSUFFICIENT_EVIDENCE, False
    if answerable == "no" and not outcome.claims:
        return ConfidenceLevel.NONE, VerificationStatus.INSUFFICIENT_EVIDENCE, False

    f = outcome.faithfulness
    has_bad = any(c.status in (ClaimStatus.UNSUPPORTED, ClaimStatus.CONTRADICTED) for c in outcome.claims)
    grounded = f >= s.high_confidence_faithfulness and not has_bad and not outcome.citations.fabricated_ids
    unresolved = [c for c in conflicts if not c.resolved]

    if f < s.low_confidence_faithfulness:
        return ConfidenceLevel.NONE, VerificationStatus.REJECTED, False
    if unresolved:
        return ConfidenceLevel.LOW, VerificationStatus.CONFLICTING_SOURCES, grounded
    if grounded and answerable == "yes" and outcome.citations.ok and top_relevance >= s.strong_relevance_score:
        return ConfidenceLevel.HIGH, VerificationStatus.VERIFIED, True
    return ConfidenceLevel.LOW, VerificationStatus.PARTIALLY_SUPPORTED, grounded


def compose_verified_answer(claims: list[VerifiedClaim]) -> str:
    """Rebuild an answer from verified content only (used when regeneration is exhausted)."""
    lines = []
    for c in claims:
        if c.status not in (ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED):
            continue
        refs = list(dict.fromkeys(e.source_id for e in c.evidence if e.quote_verified and e.relation == "supports"))
        marker = "".join(f"[{r}]" for r in refs)
        qualifier = "" if c.status == ClaimStatus.SUPPORTED else " (partially supported)"
        lines.append(f"- {c.claim.rstrip('.')}{qualifier}. {marker}".rstrip())
    if not lines:
        return ""
    return "Only the following statements could be verified against the documents:\n\n" + "\n".join(lines)
