"""Google Gemini provider (official ``google-genai`` SDK)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from app.config import Settings
from app.generation.llm_base import LLMMessage, LLMProvider, LLMResult
from app.utils.errors import ProviderConfigurationError, ProviderError, ProviderRequestRejectedError
from app.utils.metrics import LLM_ERRORS


def _retryable(exc: BaseException) -> bool:
    code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    return code in (429, 500, 502, 503, 504)


class GeminiProvider(LLMProvider):
    name = "gemini"

    def __init__(self, settings: Settings, model: str) -> None:
        if not settings.google_api_key:
            raise ProviderConfigurationError("GOOGLE_API_KEY is not set")
        from google import genai

        self.settings = settings
        self.model = model
        self.client = genai.Client(
            api_key=settings.google_api_key.get_secret_value(),
            http_options={"timeout": int(settings.llm_timeout_seconds * 1000)},
        )

    def _contents(self, messages: list[LLMMessage]) -> list[dict[str, Any]]:
        return [
            {"role": "model" if m.role == "assistant" else "user", "parts": [{"text": m.content}]} for m in messages
        ]

    def _config(self, system: str, max_tokens: int, json_schema: dict[str, Any] | None) -> Any:
        from google.genai import types

        cfg: dict[str, Any] = {
            "system_instruction": system,
            "max_output_tokens": max_tokens,
            "temperature": self.settings.llm_temperature,
        }
        if json_schema is not None:
            cfg["response_mime_type"] = "application/json"
            cfg["response_json_schema"] = json_schema
        return types.GenerateContentConfig(**cfg)

    async def _complete(
        self,
        system: str,
        messages: list[LLMMessage],
        *,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> LLMResult:
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(self.settings.llm_max_retries + 1),
                wait=wait_exponential(min=1, max=20),
                retry=retry_if_exception(_retryable),
                reraise=True,
            ):
                with attempt:
                    resp = await self.client.aio.models.generate_content(
                        model=self.model,
                        contents=self._contents(messages),
                        config=self._config(system, max_tokens, json_schema),
                    )
        except Exception as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
            if code == 400:
                raise ProviderRequestRejectedError(f"Gemini rejected the request: {exc}") from exc
            raise ProviderError(f"Gemini API error: {exc}") from exc
        usage = getattr(resp, "usage_metadata", None)
        finish = None
        if resp.candidates:
            finish = str(resp.candidates[0].finish_reason or "")
        return LLMResult(
            text=resp.text or "",
            provider=self.name,
            model=self.model,
            input_tokens=getattr(usage, "prompt_token_count", 0) or 0,
            output_tokens=getattr(usage, "candidates_token_count", 0) or 0,
            stop_reason="max_tokens" if finish and "MAX_TOKENS" in finish else finish,
        )

    async def stream(
        self, system: str, messages: list[LLMMessage], *, max_tokens: int | None = None
    ) -> AsyncIterator[str]:
        try:
            stream = await self.client.aio.models.generate_content_stream(
                model=self.model,
                contents=self._contents(messages),
                config=self._config(system, max_tokens or self.settings.llm_max_output_tokens, None),
            )
            async for chunk in stream:
                if chunk.text:
                    yield chunk.text
        except Exception as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError(f"Gemini streaming error: {exc}") from exc
