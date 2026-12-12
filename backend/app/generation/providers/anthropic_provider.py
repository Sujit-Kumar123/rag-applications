"""Anthropic Claude provider (official ``anthropic`` SDK)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import anthropic

from app.config import Settings
from app.generation.llm_base import LLMMessage, LLMProvider, LLMResult
from app.utils.errors import (
    ProviderConfigurationError,
    ProviderError,
    ProviderRefusalError,
    ProviderRequestRejectedError,
)
from app.utils.logging import get_logger
from app.utils.metrics import LLM_ERRORS

log = get_logger(__name__)

# Models that accept the server-side refusal fallback parameter.
_FALLBACK_MODELS = ("claude-fable-5", "claude-opus-5", "claude-sonnet-5-5")


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, settings: Settings, model: str) -> None:
        self.model = model
        self.settings = settings
        # API key from settings if given; otherwise the SDK resolves credentials from
        # the environment (ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN / `ant auth login` profile).
        kwargs: dict[str, Any] = {
            "timeout": settings.llm_timeout_seconds,
            "max_retries": settings.llm_max_retries,
        }
        if settings.anthropic_api_key:
            kwargs["api_key"] = settings.anthropic_api_key.get_secret_value()
        try:
            self.client = anthropic.AsyncAnthropic(**kwargs)
        except anthropic.AnthropicError as exc:
            raise ProviderConfigurationError(f"Anthropic client misconfigured: {exc}") from exc
        self.use_fallback = settings.anthropic_refusal_fallback and model.startswith(_FALLBACK_MODELS)

    def _params(
        self, system: str, messages: list[LLMMessage], max_tokens: int, json_schema: dict[str, Any] | None
    ) -> dict[str, Any]:
        output_config: dict[str, Any] = {}
        if self.settings.llm_effort:
            output_config["effort"] = self.settings.llm_effort
        if json_schema is not None:
            output_config["format"] = {"type": "json_schema", "schema": json_schema}
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": max_tokens,
            "system": system,
            "messages": [{"role": m.role, "content": m.content} for m in messages],
        }
        if output_config:
            params["output_config"] = output_config
        return params

    async def _complete(
        self,
        system: str,
        messages: list[LLMMessage],
        *,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> LLMResult:
        params = self._params(system, messages, max_tokens, json_schema)
        try:
            if self.use_fallback:
                response = await self.client.beta.messages.create(
                    **params, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
                )
            else:
                response = await self.client.messages.create(**params)
        except anthropic.BadRequestError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            if "credit balance" in str(exc.message).lower():
                # Billing arrives as a 400 but is account-wide: count it toward the circuit breaker.
                raise ProviderError(f"Anthropic rejected the request: {exc.message}") from exc
            raise ProviderRequestRejectedError(f"Anthropic rejected the request: {exc.message}") from exc
        except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderConfigurationError(f"Anthropic credentials invalid: {exc.message}") from exc
        except anthropic.RateLimitError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError("Anthropic rate limit exceeded after retries") from exc
        except anthropic.APIStatusError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError(f"Anthropic API error {exc.status_code}: {exc.message}") from exc
        except anthropic.APIConnectionError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError("Could not reach the Anthropic API") from exc

        if response.stop_reason == "refusal":
            category = getattr(getattr(response, "stop_details", None), "category", None)
            raise ProviderRefusalError(f"Model declined the request (refusal category: {category})")
        text = "".join(b.text for b in response.content if b.type == "text")
        return LLMResult(
            text=text,
            provider=self.name,
            model=response.model,
            input_tokens=response.usage.input_tokens,
            output_tokens=response.usage.output_tokens,
            stop_reason=response.stop_reason,
        )

    async def stream(
        self, system: str, messages: list[LLMMessage], *, max_tokens: int | None = None
    ) -> AsyncIterator[str]:
        params = self._params(system, messages, max_tokens or self.settings.llm_max_output_tokens, None)
        try:
            async with self.client.messages.stream(**params) as stream:
                async for text in stream.text_stream:
                    yield text
                final = await stream.get_final_message()
                if final.stop_reason == "refusal":
                    raise ProviderRefusalError("Model declined the request")
        except anthropic.APIError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError(f"Anthropic streaming error: {exc}") from exc
