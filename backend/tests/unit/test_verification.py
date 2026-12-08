"""Hallucination detection, citation validation, contradiction handling and confidence policy."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from app.config import get_settings
from app.schemas.rag import ClaimStatus, ConfidenceLevel, RetrievedChunk, VerificationStatus
from app.utils.text import quote_match_ratio
from app.verification.citation_validator import CitationValidator
from app.verification.claim_extractor import ExtractedClaim
from app.verification.contradiction_detector import ContradictionDetector
from app.verification.evidence_matcher import EvidenceCandidate
from app.verification.hallucination_detector import HallucinationDetector, faithfulness_score
from app.verification.service import VerificationOutcome, assess_confidence, compose_verified_answer
from tests.llm_doubles import ScriptedLLM

POLICY = "Full-time employees are entitled to 20 days of paid annual leave per year."


def src(
    content: str, name: str = "policy.pdf", page: int = 2, priority: int = 0, version: str | None = None
) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        filename=name,
        content=content,
        page_start=page,
        page_end=page,
        document_priority=priority,
        document_version=version,
        rerank_score=0.9,
    )


def verdict(label: str, quote: str | None, sid: str = "S1") -> dict[str, Any]:
    return {
        "verdicts": [
            {
                "claim_index": 0,
                "label": label,
                "reasoning": "r",
                "evidence_quotes": [{"source_id": sid, "quote": quote}] if quote else [],
            }
        ]
    }


async def judge(claim: str, chunk: RetrievedChunk, response: dict[str, Any]):
    llm = ScriptedLLM({"verification": lambda _u, _n: response})
    det = HallucinationDetector(llm)
    (v,) = await det.verify([ExtractedClaim(text=claim, cited_sources=["S1"])], [[EvidenceCandidate("S1", chunk, 1.0)]])
    return v


async def test_supported_claim_with_verbatim_quote() -> None:
    v = await judge("Employees get 20 days of annual leave", src(POLICY), verdict("supported", POLICY))
    assert v.status == ClaimStatus.SUPPORTED and v.supported
    assert v.evidence[0].quote_verified and v.evidence[0].page_number == 2


async def test_fabricated_evidence_quote_is_downgraded() -> None:
    """The verifier says 'supported' but its quote is not in the document → unsupported."""
    v = await judge(
        "Employees get 30 days of leave",
        src(POLICY),
        verdict("supported", "Employees are entitled to 30 days of annual leave."),
    )
    assert v.status == ClaimStatus.UNSUPPORTED
    assert "could not be found verbatim" in (v.reasoning or "")


async def test_numeric_mismatch_is_downgraded() -> None:
    v = await judge("Employees get 25 days of annual leave", src(POLICY), verdict("supported", POLICY))
    assert v.status == ClaimStatus.PARTIALLY_SUPPORTED
    assert "25" in (v.reasoning or "")


async def test_missing_verdict_is_unsupported() -> None:
    v = await judge("Anything", src(POLICY), {"verdicts": []})
    assert v.status == ClaimStatus.UNSUPPORTED


async def test_contradicted_claim() -> None:
    v = await judge("Employees get no paid leave", src(POLICY), verdict("contradicted", POLICY))
    assert v.status == ClaimStatus.CONTRADICTED and v.evidence[0].relation == "contradicts"


def test_faithfulness_score() -> None:
    from app.schemas.rag import VerifiedClaim

    def c(status: ClaimStatus) -> VerifiedClaim:
        return VerifiedClaim(claim="x", status=status, supported=status == ClaimStatus.SUPPORTED)

    assert faithfulness_score([]) == 1.0
    assert (
        faithfulness_score(
            [
                c(ClaimStatus.SUPPORTED),
                c(ClaimStatus.PARTIALLY_SUPPORTED),
                c(ClaimStatus.UNSUPPORTED),
                c(ClaimStatus.CONTRADICTED),
            ]
        )
        == 0.375
    )


async def test_citation_validator_flags_fabricated_and_misattributed_citations() -> None:
    s1, s2 = src(POLICY), src("Remote work is allowed 3 days per week.", "remote.pdf", 3)
    v = await judge("Employees get 20 days of annual leave", s1, verdict("supported", POLICY))
    v.cited_sources = ["S2"]  # cites the wrong (real) source
    sources = {"S1": s1, "S2": s2}
    report = CitationValidator().validate("Employees get 20 days. [S2] Also [S7].", [v], sources)
    assert report.fabricated_ids == ["S7"]
    assert report.unsupported_citations and not v.citation_valid
    cleaned = CitationValidator.strip_fabricated("Text [S1] and [S7].", report.fabricated_ids)
    assert "[S7]" not in cleaned and "[S1]" in cleaned
    cites = CitationValidator.build_citations("A [S1] B [S9]", sources)
    assert [c.source_id for c in cites] == ["S1"] and cites[0].page_number == 2


def _outcome(statuses: list[ClaimStatus], fabricated: list[str] | None = None) -> VerificationOutcome:
    from app.schemas.rag import VerifiedClaim
    from app.verification.citation_validator import CitationReport

    claims = [
        VerifiedClaim(claim=f"c{i}", status=s, supported=s == ClaimStatus.SUPPORTED, cited_sources=["S1"])
        for i, s in enumerate(statuses)
    ]
    return VerificationOutcome(
        claims=claims,
        faithfulness=faithfulness_score(claims),
        citations=CitationReport(fabricated_ids=fabricated or []),
    )


@pytest.mark.parametrize(
    ("statuses", "relevance", "expected"),
    [
        ([ClaimStatus.SUPPORTED] * 3, 0.9, (ConfidenceLevel.HIGH, VerificationStatus.VERIFIED)),
        (
            [ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED],
            0.9,
            (ConfidenceLevel.LOW, VerificationStatus.PARTIALLY_SUPPORTED),
        ),
        ([ClaimStatus.SUPPORTED] * 3, 0.3, (ConfidenceLevel.LOW, VerificationStatus.PARTIALLY_SUPPORTED)),
        ([ClaimStatus.UNSUPPORTED, ClaimStatus.UNSUPPORTED], 0.9, (ConfidenceLevel.NONE, VerificationStatus.REJECTED)),
    ],
)
def test_confidence_policy(statuses: list[ClaimStatus], relevance: float, expected: tuple) -> None:
    conf, status, _ = assess_confidence(
        has_evidence=True, answerable="yes", outcome=_outcome(statuses), conflicts=[], top_relevance=relevance
    )
    assert (conf, status) == expected


def test_confidence_no_evidence_abstains() -> None:
    conf, status, grounded = assess_confidence(
        has_evidence=False, answerable="no", outcome=None, conflicts=[], top_relevance=0.0
    )
    assert (conf, status, grounded) == (ConfidenceLevel.NONE, VerificationStatus.INSUFFICIENT_EVIDENCE, False)


def test_fabricated_citation_blocks_high_confidence() -> None:
    conf, _, grounded = assess_confidence(
        has_evidence=True,
        answerable="yes",
        outcome=_outcome([ClaimStatus.SUPPORTED], ["S9"]),
        conflicts=[],
        top_relevance=0.9,
    )
    assert conf != ConfidenceLevel.HIGH and not grounded


def test_compose_verified_answer_drops_unsupported() -> None:
    o = _outcome([ClaimStatus.SUPPORTED, ClaimStatus.UNSUPPORTED])
    assert "c1" not in compose_verified_answer(o.claims) and "c0" in compose_verified_answer(o.claims)
    assert compose_verified_answer(_outcome([ClaimStatus.UNSUPPORTED]).claims) == ""


async def test_contradiction_detector_surfaces_conflict_and_rejects_fake_statements() -> None:
    a = src("Employees receive 20 days of annual leave.", "handbook_2023.pdf", 4)
    b = src("Employees receive 25 days of annual leave.", "handbook_2025.pdf", 2)

    def respond(_u: str, _n: int) -> dict[str, Any]:
        return {
            "conflicts": [
                {
                    "topic": "Annual leave days",
                    "explanation": "20 vs 25 days",
                    "sides": [
                        {"source_id": "S1", "statement": "Employees receive 20 days of annual leave."},
                        {"source_id": "S2", "statement": "Employees receive 25 days of annual leave."},
                    ],
                },
                {
                    "topic": "Invented",
                    "explanation": "hallucinated conflict",
                    "sides": [
                        {"source_id": "S1", "statement": "Bonuses are paid monthly."},
                        {"source_id": "S2", "statement": "Bonuses are paid yearly."},
                    ],
                },
            ]
        }

    conflicts = await ContradictionDetector(ScriptedLLM({"contradiction_detection": respond})).detect("leave?", [a, b])
    assert len(conflicts) == 1
    c = conflicts[0]
    assert {s.filename for s in c.sides} == {"handbook_2023.pdf", "handbook_2025.pdf"} and not c.resolved

    conf, status, _ = assess_confidence(
        has_evidence=True,
        answerable="yes",
        outcome=_outcome([ClaimStatus.SUPPORTED]),
        conflicts=conflicts,
        top_relevance=0.9,
    )
    assert status == VerificationStatus.CONFLICTING_SOURCES and conf == ConfidenceLevel.LOW


async def test_conflict_resolution_by_priority_only_when_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    a = src("Employees receive 20 days of annual leave.", "old.pdf", priority=1, version="2023")
    b = src("Employees receive 25 days of annual leave.", "new.pdf", priority=5, version="2025")

    def respond(_u, _n):
        return {
            "conflicts": [
                {
                    "topic": "leave",
                    "explanation": "x",
                    "sides": [
                        {"source_id": "S1", "statement": a.content},
                        {"source_id": "S2", "statement": b.content},
                    ],
                }
            ]
        }

    monkeypatch.setattr(get_settings(), "conflict_resolution_by_priority", True)
    (c,) = await ContradictionDetector(ScriptedLLM({"contradiction_detection": respond})).detect("q", [a, b])
    assert c.resolved and "new.pdf" in (c.resolution or "")


def test_quote_match_ratio() -> None:
    assert quote_match_ratio("entitled to 20 days of paid annual leave", POLICY) == 1.0
    assert quote_match_ratio("“Entitled to 20 days” of paid annual leave.", POLICY) >= 0.85
    assert quote_match_ratio("Employees receive a company car.", POLICY) < 0.5
