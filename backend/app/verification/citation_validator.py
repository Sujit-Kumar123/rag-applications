"""Citation validation: no fabricated source ids, and citations must back their claims."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.schemas.rag import Citation, ClaimStatus, RetrievedChunk, VerifiedClaim
from app.verification.claim_extractor import CITATION_MARKER


@dataclass
class CitationReport:
    valid_ids: list[str] = field(default_factory=list)
    fabricated_ids: list[str] = field(default_factory=list)
    unsupported_citations: list[tuple[str, str]] = field(default_factory=list)  # (claim, source_id)

    @property
    def ok(self) -> bool:
        return not self.fabricated_ids and not self.unsupported_citations


class CitationValidator:
    def validate(
        self,
        answer: str,
        claims: list[VerifiedClaim],
        sources: dict[str, RetrievedChunk],
    ) -> CitationReport:
        report = CitationReport()
        cited = list(dict.fromkeys(CITATION_MARKER.findall(answer)))
        for cid in cited:
            (report.valid_ids if cid in sources else report.fabricated_ids).append(cid)
        for claim in claims:
            supporting = {e.source_id for e in claim.evidence if e.quote_verified and e.relation == "supports"}
            valid = True
            for cid in claim.cited_sources:
                if cid not in sources:
                    valid = False
                    if cid not in report.fabricated_ids:
                        report.fabricated_ids.append(cid)
                elif (
                    claim.status in (ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED)
                    and supporting
                    and cid not in supporting
                ):
                    # Cited a real source, but the verified support came from elsewhere.
                    valid = False
                    report.unsupported_citations.append((claim.claim, cid))
            if claim.status in (ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED) and not claim.cited_sources:
                valid = False
            claim.citation_valid = valid
        return report

    @staticmethod
    def strip_fabricated(answer: str, fabricated: list[str]) -> str:
        for cid in fabricated:
            answer = answer.replace(f"[{cid}]", "")
        return re.sub(r"[ \t]{2,}", " ", answer)

    @staticmethod
    def build_citations(answer: str, sources: dict[str, RetrievedChunk]) -> list[Citation]:
        out: list[Citation] = []
        for cid in dict.fromkeys(CITATION_MARKER.findall(answer)):
            chunk = sources.get(cid)
            if chunk is None:
                continue
            out.append(
                Citation(
                    source_id=cid,
                    document_id=chunk.document_id,
                    chunk_id=chunk.chunk_id,
                    filename=chunk.filename,
                    page_number=chunk.page_start,
                    section_title=chunk.section_title,
                    snippet=(chunk.text[:400] + "…") if len(chunk.text) > 400 else chunk.text,
                )
            )
        return out
