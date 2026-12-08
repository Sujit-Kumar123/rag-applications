"""Grounded, structured answer generation."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.generation.llm_base import LLMMessage, LLMProvider
from app.generation.prompts import (
    GROUNDED_ANSWER_SYSTEM,
    REGENERATION_FEEDBACK,
    format_sources,
)
from app.schemas.rag import RetrievedChunk


class DraftClaim(BaseModel):
    text: str
    source_ids: list[str]


class DraftConflict(BaseModel):
    topic: str
    explanation: str
    source_ids: list[str]
    statements: list[str]


class DraftAnswer(BaseModel):
    """Structured output requested from the generator LLM."""

    answerable: Literal["yes", "partial", "no"]
    answer: str
    claims: list[DraftClaim] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    conflicts: list[DraftConflict] = Field(default_factory=list)
    clarification_question: str = ""


class AnswerGenerator:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm

    async def generate(
        self,
        question: str,
        chunks: list[RetrievedChunk],
        *,
        feedback: str | None = None,
        previous: DraftAnswer | None = None,
    ) -> DraftAnswer:
        user = (
            f"{format_sources(chunks)}\n\n"
            f"<question>\n{question}\n</question>\n\n"
            "Answer the question using only the sources above, following every rule."
        )
        messages = [LLMMessage("user", user)]
        if feedback and previous is not None:
            messages.append(LLMMessage("assistant", previous.model_dump_json()))
            messages.append(LLMMessage("user", REGENERATION_FEEDBACK.format(problems=feedback)))
        return await self.llm.complete_structured(
            GROUNDED_ANSWER_SYSTEM,
            messages,
            DraftAnswer,
            purpose="regeneration" if feedback else "generation",
        )
