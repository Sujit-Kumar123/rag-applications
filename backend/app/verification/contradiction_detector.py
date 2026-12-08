"""Cross-document contradiction detection with optional priority/version resolution."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.config import get_settings
from app.generation.llm_base import LLMMessage, LLMProvider
from app.generation.prompts import CONTRADICTION_SYSTEM, format_sources
from app.schemas.rag import Conflict, ConflictSide, RetrievedChunk
from app.utils.errors import ProviderError
from app.utils.logging import get_logger
from app.utils.text import quote_match_ratio

log = get_logger(__name__)


class ConflictSideLLM(BaseModel):
    source_id: str
    statement: str


class ConflictLLM(BaseModel):
    topic: str
    explanation: str
    sides: list[ConflictSideLLM]


class ConflictList(BaseModel):
    conflicts: list[ConflictLLM] = Field(default_factory=list)


class ContradictionDetector:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm
        self.settings = get_settings()

    async def detect(self, question: str, chunks: list[RetrievedChunk]) -> list[Conflict]:
        if len({c.document_id for c in chunks}) < 2:
            return []  # conflicts are only reported *between* documents
        try:
            result = await self.llm.complete_structured(
                CONTRADICTION_SYSTEM,
                [
                    LLMMessage(
                        "user",
                        f"{format_sources(chunks)}\n\n<question>{question}</question>\n"
                        "List conflicts relevant to the question (empty list if none).",
                    )
                ],
                ConflictList,
                max_tokens=3000,
                purpose="contradiction_detection",
            )
        except ProviderError as exc:
            log.warning("contradiction_detection_failed", error=str(exc))
            return []
        labelled = {f"S{i + 1}": c for i, c in enumerate(chunks)}
        conflicts: list[Conflict] = []
        for item in result.conflicts:
            sides: list[ConflictSide] = []
            for side in item.sides:
                chunk = labelled.get(side.source_id)
                # Reject sides whose statement is not actually present in the source.
                if (
                    chunk is None
                    or quote_match_ratio(side.statement, chunk.content) < self.settings.evidence_quote_min_ratio
                ):
                    continue
                sides.append(
                    ConflictSide(
                        source_id=side.source_id,
                        document_id=chunk.document_id,
                        filename=chunk.filename,
                        page_number=chunk.page_start,
                        statement=side.statement,
                    )
                )
            if len({s.document_id for s in sides}) >= 2:
                conflicts.append(
                    self._resolve(Conflict(topic=item.topic, explanation=item.explanation, sides=sides), labelled)
                )
        return conflicts

    def _resolve(self, conflict: Conflict, labelled: dict[str, RetrievedChunk]) -> Conflict:
        """Resolve only when explicitly configured and priorities differ."""
        if not self.settings.conflict_resolution_by_priority:
            return conflict
        ranked = sorted(
            conflict.sides,
            key=lambda s: (labelled[s.source_id].document_priority, labelled[s.source_id].document_version or ""),
            reverse=True,
        )
        top, second = labelled[ranked[0].source_id], labelled[ranked[1].source_id]
        if (top.document_priority, top.document_version or "") == (
            second.document_priority,
            second.document_version or "",
        ):
            return conflict
        conflict.resolved = True
        conflict.resolution = (
            f"Resolved in favour of {top.filename} [{ranked[0].source_id}] by configured document "
            f"priority/version (priority={top.document_priority}, version={top.document_version or 'n/a'})."
        )
        return conflict
