"""Deterministic LLM test doubles (tests only — never used by the application).

``ExtractiveLLM`` answers by copying the best-matching source sentence, and
verifies claims by literal matching. ``ScriptedLLM`` lets a test dictate the
reply for each pipeline purpose (e.g. inject a hallucinated claim).
"""

from __future__ import annotations

import json
import re
from collections.abc import AsyncIterator, Callable
from typing import Any

from app.generation.llm_base import LLMMessage, LLMProvider, LLMResult
from app.utils.errors import ProviderError
from app.utils.text import quote_match_ratio, split_sentences, tokenize

_SOURCE = re.compile(r'<source id="(S\d+)"[^>]*>\n(.*?)\n</source>', re.DOTALL)
_PASSAGE = re.compile(r'<passage source_id="(S\d+)"[^>]*>\n(.*?)\n</passage>', re.DOTALL)
_ITEM = re.compile(r'<item claim_index="(\d+)">\s*<claim>(.*?)</claim>(.*?)</item>', re.DOTALL)
_STOP = {"the", "a", "an", "of", "is", "are", "what", "how", "many", "do", "does", "to", "in", "for", "and", "on"}


def _unescape(t: str) -> str:
    return t.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _purpose_of(system: str) -> str:
    if "prepare search queries" in system:
        return "query_rewrite"
    if "extract atomic factual claims" in system:
        return "claim_extraction"
    if "fact-checking judge" in system:
        return "verification"
    if "detect factual conflicts" in system:
        return "contradiction_detection"
    if "grade an answer" in system:
        return "eval_correctness"
    return "generation"


class BaseDouble(LLMProvider):
    name = "test-double"
    model = "test-double"

    def __init__(self) -> None:
        self.calls: list[str] = []

    def respond(self, purpose: str, system: str, messages: list[LLMMessage]) -> dict[str, Any]:
        raise NotImplementedError

    async def _complete(self, system, messages, *, max_tokens, json_schema) -> LLMResult:
        purpose = _purpose_of(system)
        self.calls.append(purpose)
        data = self.respond(purpose, system, messages)
        return LLMResult(
            text=json.dumps(data), provider=self.name, model=self.model, input_tokens=100, output_tokens=50
        )

    async def stream(self, system, messages, *, max_tokens=None) -> AsyncIterator[str]:
        yield "streaming not used"


class ExtractiveLLM(BaseDouble):
    def respond(self, purpose: str, system: str, messages: list[LLMMessage]) -> dict[str, Any]:
        user = messages[0].content
        if purpose == "query_rewrite":
            q = re.search(r"<latest_question>\n(.*?)\n</latest_question>", user, re.DOTALL).group(1)
            return {"standalone_question": q, "search_queries": [q], "is_ambiguous": False}
        if purpose == "generation":
            return self.generate(user)
        if purpose == "claim_extraction":
            answer = re.search(r"<answer>\n(.*?)\n</answer>", user, re.DOTALL).group(1)
            claims = []
            for sent in split_sentences(answer):
                cited = re.findall(r"\[(S\d+)\]", sent)
                text = re.sub(r"\s*\[S\d+\]", "", sent).strip()
                if text:
                    claims.append({"text": text, "cited_sources": cited})
            return {"claims": claims}
        if purpose == "verification":
            return self.verify(user)
        if purpose == "contradiction_detection":
            return {"conflicts": []}
        if purpose == "eval_correctness":
            return {"score": 1.0, "reasoning": "double"}
        raise AssertionError(purpose)

    def generate(self, user: str) -> dict[str, Any]:
        question = re.search(r"<question>\n(.*?)\n</question>", user, re.DOTALL).group(1)
        q_tokens = {t for t in tokenize(question) if t not in _STOP}
        best: tuple[int, str, str] | None = None
        for sid, body in _SOURCE.findall(user):
            for sent in split_sentences(_unescape(body)):
                overlap = len(q_tokens & set(tokenize(sent)))
                if overlap and (best is None or overlap > best[0]):
                    best = (overlap, sid, sent.strip())
        if best is None:
            return {
                "answerable": "no",
                "answer": "The documents do not contain this information.",
                "claims": [],
                "missing_information": [question],
                "conflicts": [],
                "clarification_question": "",
            }
        _, sid, sent = best
        sent = sent.rstrip(".")
        return {
            "answerable": "yes",
            "answer": f"{sent}. [{sid}]",
            "claims": [{"text": sent, "source_ids": [sid]}],
            "missing_information": [],
            "conflicts": [],
            "clarification_question": "",
        }

    def verify(self, user: str) -> dict[str, Any]:
        verdicts = []
        for idx, claim, rest in _ITEM.findall(user):
            claim = _unescape(claim)
            label, quotes = "unsupported", []
            for sid, body in _PASSAGE.findall(rest):
                body = _unescape(body)
                for sent in split_sentences(body):
                    if quote_match_ratio(claim, sent) >= 0.9:
                        label, quotes = "supported", [{"source_id": sid, "quote": sent}]
                        break
                if quotes:
                    break
            verdicts.append(
                {
                    "claim_index": int(idx),
                    "label": label,
                    "reasoning": "literal match" if quotes else "not found",
                    "evidence_quotes": quotes,
                }
            )
        return {"verdicts": verdicts}


class ScriptedLLM(ExtractiveLLM):
    """Extractive behaviour, with per-purpose overrides supplied by the test."""

    def __init__(self, overrides: dict[str, Callable[[str, int], dict[str, Any]]]) -> None:
        super().__init__()
        self.overrides = overrides
        self.counts: dict[str, int] = {}

    def respond(self, purpose: str, system: str, messages: list[LLMMessage]) -> dict[str, Any]:
        n = self.counts.get(purpose, 0)
        self.counts[purpose] = n + 1
        if purpose in self.overrides:
            return self.overrides[purpose](messages[-1].content if purpose != "generation" else messages[0].content, n)
        return super().respond(purpose, system, messages)


class FailingLLM(BaseDouble):
    """Simulates an upstream provider outage."""

    async def _complete(self, system, messages, *, max_tokens, json_schema) -> LLMResult:
        raise ProviderError("Anthropic API error 529: overloaded")
