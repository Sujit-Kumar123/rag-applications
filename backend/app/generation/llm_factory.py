"""LLM provider factory. Providers are selected and configured from settings only."""

from __future__ import annotations

from functools import lru_cache

from app.config import LLMProviderName, get_settings
from app.generation.llm_base import LLMProvider
from app.utils.errors import ProviderConfigurationError
from app.utils.logging import get_logger

log = get_logger(__name__)


def create_llm(provider: LLMProviderName | str, model: str) -> LLMProvider:
    settings = get_settings()
    match LLMProviderName(provider):
        case LLMProviderName.ANTHROPIC:
            from app.generation.providers.anthropic_provider import AnthropicProvider

            return AnthropicProvider(settings, model)
        case LLMProviderName.OPENAI:
            from app.generation.providers.openai_provider import OpenAIProvider

            return OpenAIProvider(settings, model)
        case LLMProviderName.AZURE_OPENAI:
            from app.generation.providers.openai_provider import AzureOpenAIProvider

            return AzureOpenAIProvider(settings, model)
        case LLMProviderName.OPENROUTER:
            from app.generation.providers.openai_provider import OpenRouterProvider

            return OpenRouterProvider(settings, model)
        case LLMProviderName.GEMINI:
            from app.generation.providers.gemini_provider import GeminiProvider

            return GeminiProvider(settings, model)
        case LLMProviderName.OLLAMA:
            from app.generation.providers.ollama_provider import OllamaProvider

            return OllamaProvider(settings, model)
    raise ProviderConfigurationError(f"Unsupported LLM provider: {provider}")


@lru_cache
def _cached(provider: str, model: str) -> LLMProvider:
    return create_llm(provider, model)


def _parse_entry(entry: str) -> tuple[str, str]:
    provider, _, model = entry.partition(":")
    return provider.strip(), model.strip()


@lru_cache
def _chain(primary: tuple[str, str], fallbacks: tuple[tuple[str, str], ...]) -> LLMProvider:
    """Primary alone, or a FallbackLLM over primary + fallbacks.

    A provider that cannot even be constructed (e.g. its API key is not set) is
    left out of the chain with an error log, so one misconfigured fallback does
    not take the service down. If no provider can be built, the primary's error
    is raised.
    """
    if not fallbacks:
        return _cached(*primary)
    from app.generation.fallback import FallbackLLM

    built: list[LLMProvider] = []
    first_error: ProviderConfigurationError | None = None
    for provider, model in dict.fromkeys((primary, *fallbacks)):  # de-duplicate, keep order
        try:
            built.append(_cached(provider, model))
        except (ProviderConfigurationError, ValueError) as exc:
            log.error("llm_provider_unavailable", provider=provider, model=model, error=str(exc))
            if first_error is None:
                first_error = (
                    exc if isinstance(exc, ProviderConfigurationError) else ProviderConfigurationError(str(exc))
                )
    if not built:
        assert first_error is not None
        raise first_error
    s = get_settings()
    return FallbackLLM(
        built,
        failure_threshold=s.llm_fallback_failure_threshold,
        cooldown_seconds=s.llm_fallback_cooldown_seconds,
    )


def get_generator_llm() -> LLMProvider:
    s = get_settings()
    return _chain((s.llm_provider.value, s.llm_model), tuple(_parse_entry(e) for e in s.llm_fallbacks))


def get_verifier_llm() -> LLMProvider:
    """Independent verifier; configure VERIFIER_PROVIDER/VERIFIER_MODEL to use a different model."""
    s = get_settings()
    return _chain(
        (s.effective_verifier_provider.value, s.effective_verifier_model),
        tuple(_parse_entry(e) for e in s.effective_verifier_fallbacks),
    )
