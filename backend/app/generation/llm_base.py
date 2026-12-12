"""Provider-neutral LLM interface, structured-output helpers and usage tracking."""

from __future__ import annotations

import copy
import json
import re
import time
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ValidationError

from app.config import get_settings
from app.utils.errors import ProviderError
from app.utils.logging import get_logger
from app.utils.metrics import LLM_TOKENS

log = get_logger(__name__)

T = TypeVar("T", bound=BaseModel)


@dataclass
class LLMMessage:
    role: Literal["user", "assistant"]
    content: str


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    stop_reason: str | None = None


def model_price(model: str) -> dict[str, float] | None:
    """Price per 1M tokens: exact match, else the longest configured prefix
    (providers report dated ids such as ``gpt-4.1-2025-04-14``)."""
    table = get_settings().model_pricing
    if model in table:
        return table[model]
    prefixes = [k for k in table if model.startswith(k)]
    return table[max(prefixes, key=len)] if prefixes else None


@dataclass
class UsageTracker:
    """Accumulates token usage / cost / latency for one request (via contextvar)."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    llm_latency_ms: int = 0
    cost_usd: float = 0.0
    by_purpose: dict[str, dict[str, int]] = field(default_factory=dict)

    def record(self, result: LLMResult, purpose: str) -> None:
        self.calls += 1
        self.input_tokens += result.input_tokens
        self.output_tokens += result.output_tokens
        self.llm_latency_ms += result.latency_ms
        pricing = model_price(result.model)
        if pricing:
            self.cost_usd += (
                result.input_tokens * pricing.get("input", 0) + result.output_tokens * pricing.get("output", 0)
            ) / 1_000_000
        slot = self.by_purpose.setdefault(purpose, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
        slot["calls"] += 1
        slot["input_tokens"] += result.input_tokens
        slot["output_tokens"] += result.output_tokens

    def as_dict(self) -> dict[str, Any]:
        return {
            "llm_calls": self.calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "total_tokens": self.input_tokens + self.output_tokens,
            "llm_latency_ms": self.llm_latency_ms,
            "cost_usd": round(self.cost_usd, 6),
            "by_purpose": self.by_purpose,
        }


usage_ctx: ContextVar[UsageTracker | None] = ContextVar("llm_usage", default=None)


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """Pydantic schema → strict JSON schema (refs inlined, all props required,
    ``additionalProperties: false``) accepted by Anthropic/OpenAI structured outputs."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return resolve(copy.deepcopy(defs[name]))
            out = {k: resolve(v) for k, v in node.items() if k not in ("title", "default")}
            if out.get("type") == "object" and "properties" in out:
                out["required"] = list(out["properties"].keys())
                out["additionalProperties"] = False
            return out
        if isinstance(node, list):
            return [resolve(n) for n in node]
        return node

    return resolve(schema)


_JSON_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL)


def extract_json(text: str) -> Any:
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    fence = _JSON_FENCE.search(text)
    if fence:
        return json.loads(fence.group(1))
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        return json.loads(text[start : end + 1])
    raise json.JSONDecodeError("No JSON object found", text, 0)


class LLMProvider(ABC):
    name: str
    model: str

    @abstractmethod
    async def _complete(
        self,
        system: str,
        messages: list[LLMMessage],
        *,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> LLMResult: ...

    @abstractmethod
    def stream(
        self, system: str, messages: list[LLMMessage], *, max_tokens: int | None = None
    ) -> AsyncIterator[str]: ...

    async def complete(
        self,
        system: str,
        messages: list[LLMMessage],
        *,
        max_tokens: int | None = None,
        json_schema: dict[str, Any] | None = None,
        purpose: str = "generic",
    ) -> LLMResult:
        start = time.perf_counter()
        result = await self._complete(
            system,
            messages,
            max_tokens=max_tokens or get_settings().llm_max_output_tokens,
            json_schema=json_schema,
        )
        result.latency_ms = int((time.perf_counter() - start) * 1000)
        LLM_TOKENS.labels(self.name, result.model, "input").inc(result.input_tokens)
        LLM_TOKENS.labels(self.name, result.model, "output").inc(result.output_tokens)
        tracker = usage_ctx.get()
        if tracker is not None:
            tracker.record(result, purpose)
        log.debug(
            "llm_call",
            provider=self.name,
            model=result.model,
            purpose=purpose,
            latency_ms=result.latency_ms,
            in_tok=result.input_tokens,
            out_tok=result.output_tokens,
        )
        return result

    async def complete_structured(
        self,
        system: str,
        messages: list[LLMMessage],
        output_model: type[T],
        *,
        max_tokens: int | None = None,
        purpose: str = "generic",
    ) -> T:
        """Structured output validated against a Pydantic model (one repair retry)."""
        schema = strict_json_schema(output_model)
        convo = list(messages)
        last_error: Exception | None = None
        for _ in range(2):
            result = await self.complete(system, convo, max_tokens=max_tokens, json_schema=schema, purpose=purpose)
            if result.stop_reason == "max_tokens":
                last_error = ProviderError("LLM output truncated (max_tokens)")
                break
            try:
                return output_model.model_validate(extract_json(result.text))
            except (json.JSONDecodeError, ValidationError) as exc:
                last_error = exc
                log.warning("llm_structured_output_invalid", purpose=purpose, error=str(exc)[:300])
                convo = [
                    *messages,
                    LLMMessage("assistant", result.text[:8000] or "{}"),
                    LLMMessage(
                        "user",
                        "Your previous reply was not valid JSON for the required schema. "
                        f"Error: {str(exc)[:500]}. Reply again with only the corrected JSON object.",
                    ),
                ]
        raise ProviderError(f"LLM returned invalid structured output for '{purpose}': {last_error}")
