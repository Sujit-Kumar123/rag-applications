"""LLM provider factory. Providers are selected and configured from settings only."""

from __future__ import annotations

from functools import lru_cache

from app.config import LLMProviderName, get_settings
from app.generation.llm_base import LLMProvider
from app.utils.errors import ProviderConfigurationError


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


def get_generator_llm() -> LLMProvider:
    s = get_settings()
    return _cached(s.llm_provider.value, s.llm_model)


def get_verifier_llm() -> LLMProvider:
    """Independent verifier; configure VERIFIER_PROVIDER/VERIFIER_MODEL to use a different model."""
    s = get_settings()
    return _cached(s.effective_verifier_provider.value, s.effective_verifier_model)
