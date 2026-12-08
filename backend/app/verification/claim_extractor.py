"""Independent claim extraction from a generated answer."""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.generation.llm_base import LLMMessage, LLMProvider
from app.generation.prompts import CLAIM_EXTRACTION_SYSTEM
from app.utils.errors import ProviderError
from app.utils.logging import get_logger

log = get_logger(__name__)

CITATION_MARKER = re.compile(r"\[(S\d+)\]")


class ExtractedClaim(BaseModel):
    text: str
    cited_sources: list[str] = Field(default_factory=list)


class ClaimList(BaseModel):
    claims: list[ExtractedClaim]


class ClaimExtractor:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    async def extract(self, answer: str, fallback: list[ExtractedClaim] | None = None) -> list[ExtractedClaim]:
        if not answer.strip():
            return []
        try:
            result = await self.llm.complete_structured(
                CLAIM_EXTRACTION_SYSTEM,
                [LLMMessage("user", f"<answer>\n{answer}\n</answer>")],
                ClaimList,
                max_tokens=4000,
                purpose="claim_extraction",
            )
            claims = [c for c in result.claims if c.text.strip()]
        except ProviderError:
            if fallback is None:
                raise
            # The generator's own claim list is still checked independently below.
            log.warning("claim_extraction_failed_using_generator_claims")
            claims = fallback
        for c in claims:
            c.cited_sources = list(dict.fromkeys(s.strip("[] ") for s in c.cited_sources if s.strip()))
        return claims


def citation_markers(text: str) -> list[str]:
    return list(dict.fromkeys(CITATION_MARKER.findall(text)))
