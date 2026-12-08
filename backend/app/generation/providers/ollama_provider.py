"""Ollama provider (native REST API, local models)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import Settings
from app.generation.llm_base import LLMMessage, LLMProvider, LLMResult
from app.utils.errors import ProviderError
from app.utils.metrics import LLM_ERRORS


class OllamaProvider(LLMProvider):
    name = "ollama"

    def __init__(self, settings: Settings, model: str) -> None:
        self.settings = settings
        self.model = model
        self.base_url = settings.ollama_base_url.rstrip("/")

    def _payload(self, system: str, messages: list[LLMMessage], max_tokens: int, stream: bool) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": [{"role": "system", "content": system}]
            + [{"role": m.role, "content": m.content} for m in messages],
            "stream": stream,
            "options": {"temperature": self.settings.llm_temperature, "num_predict": max_tokens},
        }

    async def _complete(
        self,
        system: str,
        messages: list[LLMMessage],
        *,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> LLMResult:
        payload = self._payload(system, messages, max_tokens, stream=False)
        if json_schema is not None:
            payload["format"] = json_schema
        try:
            async with httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds) as client:
                async for attempt in AsyncRetrying(
                    stop=stop_after_attempt(self.settings.llm_max_retries + 1),
                    wait=wait_exponential(min=1, max=10),
                    retry=retry_if_exception_type(httpx.TransportError),
                    reraise=True,
                ):
                    with attempt:
                        resp = await client.post(f"{self.base_url}/api/chat", json=payload)
                        resp.raise_for_status()
        except httpx.HTTPError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError(f"Ollama error: {exc}") from exc
        data = resp.json()
        return LLMResult(
            text=data.get("message", {}).get("content", ""),
            provider=self.name,
            model=self.model,
            input_tokens=data.get("prompt_eval_count", 0) or 0,
            output_tokens=data.get("eval_count", 0) or 0,
            stop_reason="max_tokens" if data.get("done_reason") == "length" else data.get("done_reason"),
        )

    async def stream(
        self, system: str, messages: list[LLMMessage], *, max_tokens: int | None = None
    ) -> AsyncIterator[str]:
        payload = self._payload(system, messages, max_tokens or self.settings.llm_max_output_tokens, stream=True)
        try:
            async with (
                httpx.AsyncClient(timeout=self.settings.llm_timeout_seconds) as client,
                client.stream("POST", f"{self.base_url}/api/chat", json=payload) as resp,
            ):
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    if not line:
                        continue
                    piece = json.loads(line).get("message", {}).get("content")
                    if piece:
                        yield piece
        except httpx.HTTPError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError(f"Ollama streaming error: {exc}") from exc
