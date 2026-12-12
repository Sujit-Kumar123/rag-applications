"""OpenAI, Azure OpenAI and OpenRouter providers (official ``openai`` SDK)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import openai

from app.config import Settings
from app.generation.llm_base import LLMMessage, LLMProvider, LLMResult
from app.utils.errors import (
    ProviderConfigurationError,
    ProviderError,
    ProviderRefusalError,
    ProviderRequestRejectedError,
)
from app.utils.metrics import LLM_ERRORS


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, settings: Settings, model: str, client: Any | None = None) -> None:
        self.settings = settings
        self.model = model
        if client is not None:
            self.client = client
            return
        if not settings.openai_api_key:
            raise ProviderConfigurationError("OPENAI_API_KEY is not set")
        self.client = openai.AsyncOpenAI(
            api_key=settings.openai_api_key.get_secret_value(),
            base_url=settings.openai_base_url,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )

    def _messages(self, system: str, messages: list[LLMMessage]) -> list[dict[str, str]]:
        return [{"role": "system", "content": system}] + [{"role": m.role, "content": m.content} for m in messages]

    async def _complete(
        self,
        system: str,
        messages: list[LLMMessage],
        *,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> LLMResult:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": self._messages(system, messages),
            "max_completion_tokens": max_tokens,
            "temperature": self.settings.llm_temperature,
        }
        if json_schema is not None:
            kwargs["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "structured_output", "schema": json_schema, "strict": True},
            }
        try:
            resp = await self.client.chat.completions.create(**kwargs)
        except openai.AuthenticationError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderConfigurationError(f"{self.name} credentials invalid") from exc
        except openai.BadRequestError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            if exc.code == "content_filter":
                # Azure content management blocked the prompt: a safety decision, not routed around.
                raise ProviderRefusalError(f"{self.name} content filter blocked the request") from exc
            raise ProviderRequestRejectedError(f"{self.name} rejected the request: {exc}") from exc
        except openai.APIError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError(f"{self.name} API error: {exc}") from exc
        choice = resp.choices[0]
        if getattr(choice.message, "refusal", None):
            raise ProviderRefusalError(f"Model declined the request: {choice.message.refusal}")
        finish = choice.finish_reason
        if finish == "content_filter":
            raise ProviderRefusalError(f"{self.name} content filter blocked the response")
        return LLMResult(
            text=choice.message.content or "",
            provider=self.name,
            model=resp.model or self.model,
            input_tokens=resp.usage.prompt_tokens if resp.usage else 0,
            output_tokens=resp.usage.completion_tokens if resp.usage else 0,
            stop_reason="max_tokens" if finish == "length" else finish,
        )

    async def stream(
        self, system: str, messages: list[LLMMessage], *, max_tokens: int | None = None
    ) -> AsyncIterator[str]:
        try:
            stream = await self.client.chat.completions.create(
                model=self.model,
                messages=self._messages(system, messages),
                max_completion_tokens=max_tokens or self.settings.llm_max_output_tokens,
                temperature=self.settings.llm_temperature,
                stream=True,
            )
            async for event in stream:
                if event.choices and event.choices[0].delta.content:
                    yield event.choices[0].delta.content
        except openai.APIError as exc:
            LLM_ERRORS.labels(self.name, self.model).inc()
            raise ProviderError(f"{self.name} streaming error: {exc}") from exc


class AzureOpenAIProvider(OpenAIProvider):
    name = "azure_openai"

    def __init__(self, settings: Settings, model: str) -> None:
        if not (settings.azure_openai_api_key and settings.azure_openai_endpoint):
            raise ProviderConfigurationError("AZURE_OPENAI_API_KEY and AZURE_OPENAI_ENDPOINT must be set")
        client = openai.AsyncAzureOpenAI(
            api_key=settings.azure_openai_api_key.get_secret_value(),
            azure_endpoint=settings.azure_openai_endpoint,
            api_version=settings.azure_openai_api_version,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
        # On Azure the "model" is the deployment name.
        super().__init__(settings, settings.azure_openai_deployment or model, client=client)


class OpenRouterProvider(OpenAIProvider):
    name = "openrouter"

    def __init__(self, settings: Settings, model: str) -> None:
        if not settings.openrouter_api_key:
            raise ProviderConfigurationError("OPENROUTER_API_KEY is not set")
        client = openai.AsyncOpenAI(
            api_key=settings.openrouter_api_key.get_secret_value(),
            base_url=settings.openrouter_base_url,
            timeout=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
        )
        super().__init__(settings, model, client=client)
