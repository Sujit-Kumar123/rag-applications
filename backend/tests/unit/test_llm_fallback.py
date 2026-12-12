"""Provider fallback chain + circuit breaker (no network: providers are in-memory fakes)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest

from app.config import Settings
from app.generation.fallback import CircuitRegistry, FallbackLLM
from app.generation.llm_base import LLMMessage, LLMProvider, LLMResult, UsageTracker, usage_ctx
from app.utils.errors import ProviderConfigurationError, ProviderError, ProviderRefusalError

MSG = [LLMMessage(role="user", content="hi")]


class FakeProvider(LLMProvider):
    def __init__(
        self,
        name: str,
        model: str,
        *,
        error: Exception | None = None,
        tokens: list[str] | None = None,
        fail_after_tokens: int | None = None,
    ) -> None:
        self.name, self.model = name, model
        self.error = error
        self.tokens = tokens or ["hello ", "world"]
        self.fail_after_tokens = fail_after_tokens
        self.calls = 0

    async def _complete(
        self, system: str, messages: list[LLMMessage], *, max_tokens: int, json_schema: dict[str, Any] | None
    ) -> LLMResult:
        self.calls += 1
        if self.error:
            raise self.error
        return LLMResult(
            text=f"from {self.name}", provider=self.name, model=self.model, input_tokens=3, output_tokens=2
        )

    async def stream(
        self, system: str, messages: list[LLMMessage], *, max_tokens: int | None = None
    ) -> AsyncIterator[str]:
        self.calls += 1
        for i, t in enumerate(self.tokens):
            if self.fail_after_tokens is not None and i == self.fail_after_tokens:
                raise ProviderError("stream broke")
            yield t
        if self.error and self.fail_after_tokens is None:
            raise self.error


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def chain(*providers: LLMProvider, threshold: int = 2, cooldown: float = 300, clock: Clock | None = None):
    return FallbackLLM(
        list(providers),
        failure_threshold=threshold,
        cooldown_seconds=cooldown,
        registry=CircuitRegistry(clock or Clock()),
    )


BILLING = ProviderError("Anthropic rejected the request: 400 Your credit balance is too low")


async def test_falls_back_when_primary_fails_and_attributes_usage_to_fallback() -> None:
    primary = FakeProvider("anthropic", "claude-opus-5-5", error=BILLING)
    backup = FakeProvider("azure_openai", "gpt-4.1")
    tracker = UsageTracker()
    token = usage_ctx.set(tracker)
    try:
        result = await chain(primary, backup).complete("sys", MSG, purpose="generation")
    finally:
        usage_ctx.reset(token)
    assert result.text == "from azure_openai" and result.provider == "azure_openai"
    assert primary.calls == 1 and backup.calls == 1
    assert tracker.calls == 1 and tracker.by_purpose["generation"]["calls"] == 1  # only the call that answered


async def test_configuration_errors_also_fall_back() -> None:
    primary = FakeProvider("anthropic", "m", error=ProviderConfigurationError("credentials invalid"))
    result = await chain(primary, FakeProvider("gemini", "g")).complete("sys", MSG)
    assert result.provider == "gemini"


async def test_refusal_is_not_routed_to_another_provider() -> None:
    primary = FakeProvider("anthropic", "m", error=ProviderRefusalError("Model declined the request"))
    backup = FakeProvider("azure_openai", "gpt-4.1")
    with pytest.raises(ProviderRefusalError):
        await chain(primary, backup).complete("sys", MSG)
    assert backup.calls == 0


async def test_all_providers_failing_raises_provider_error() -> None:
    a = FakeProvider("anthropic", "m", error=BILLING)
    b = FakeProvider("azure_openai", "gpt-4.1", error=ProviderError("azure down"))
    with pytest.raises(ProviderError, match="All LLM providers failed; last error: azure down"):
        await chain(a, b).complete("sys", MSG)


async def test_circuit_opens_after_threshold_then_probes_after_cooldown() -> None:
    clock = Clock()
    primary = FakeProvider("anthropic", "m", error=BILLING)
    backup = FakeProvider("azure_openai", "gpt-4.1")
    llm = chain(primary, backup, threshold=2, cooldown=300, clock=clock)

    await llm.complete("sys", MSG)
    await llm.complete("sys", MSG)
    assert primary.calls == 2  # second consecutive failure opens the circuit
    await llm.complete("sys", MSG)
    await llm.complete("sys", MSG)
    assert primary.calls == 2 and backup.calls == 4  # primary skipped while open

    clock.t += 301
    primary.error = None  # provider recovered (e.g. credit topped up)
    result = await llm.complete("sys", MSG)
    assert result.provider == "anthropic" and primary.calls == 3  # probe succeeded, primary is back


async def test_success_resets_failure_count() -> None:
    primary = FakeProvider("anthropic", "m", error=BILLING)
    llm = chain(primary, FakeProvider("azure_openai", "gpt-4.1"), threshold=2)
    await llm.complete("sys", MSG)  # 1 failure
    primary.error = None
    await llm.complete("sys", MSG)  # success resets
    primary.error = BILLING
    await llm.complete("sys", MSG)  # 1 failure again, not 2
    await llm.complete("sys", MSG)
    assert primary.calls == 4


async def test_all_circuits_open_still_attempts_rather_than_failing_blind() -> None:
    a = FakeProvider("anthropic", "m", error=BILLING)
    b = FakeProvider("azure_openai", "gpt-4.1", error=ProviderError("down"))
    llm = chain(a, b, threshold=1)
    with pytest.raises(ProviderError):
        await llm.complete("sys", MSG)
    b.error = None
    result = await llm.complete("sys", MSG)  # both open: try all in order anyway
    assert result.provider == "azure_openai"


async def test_structured_output_goes_through_fallback() -> None:
    from pydantic import BaseModel

    class Out(BaseModel):
        value: int

    class JsonProvider(FakeProvider):
        async def _complete(self, system, messages, *, max_tokens, json_schema):  # type: ignore[override]
            return LLMResult(text='{"value": 7}', provider=self.name, model=self.model)

    out = await chain(FakeProvider("anthropic", "m", error=BILLING), JsonProvider("gemini", "g")).complete_structured(
        "sys", MSG, Out
    )
    assert out.value == 7


async def _collect(it: AsyncIterator[str]) -> str:
    return "".join([t async for t in it])


async def test_stream_falls_back_before_first_token() -> None:
    primary = FakeProvider("anthropic", "m", fail_after_tokens=0)
    backup = FakeProvider("azure_openai", "gpt-4.1", tokens=["ok"])
    assert await _collect(chain(primary, backup).stream("sys", MSG)) == "ok"


async def test_stream_does_not_splice_answers_after_tokens_were_sent() -> None:
    primary = FakeProvider("anthropic", "m", tokens=["partial ", "answer"], fail_after_tokens=1)
    backup = FakeProvider("azure_openai", "gpt-4.1", tokens=["other"])
    with pytest.raises(ProviderError, match="stream broke"):
        await _collect(chain(primary, backup).stream("sys", MSG))
    assert backup.calls == 0


def test_settings_parse_and_validate_fallbacks() -> None:
    s = Settings(llm_fallbacks="azure_openai:gpt-4.1, gemini:gemini-2.5-flash")  # type: ignore[arg-type]
    assert s.llm_fallbacks == ["azure_openai:gpt-4.1", "gemini:gemini-2.5-flash"]
    assert s.effective_verifier_fallbacks == s.llm_fallbacks
    assert Settings(llm_fallbacks="gemini:g", verifier_fallbacks="").effective_verifier_fallbacks == []  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="provider:model"):
        Settings(llm_fallbacks="gpt-4.1")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        Settings(llm_fallbacks="nosuchprovider:x")  # type: ignore[arg-type]


def test_factory_skips_fallbacks_that_cannot_be_built(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.generation.llm_factory as factory

    good = FakeProvider("azure_openai", "gpt-4.1")

    def fake_create(provider: str, model: str) -> LLMProvider:
        if provider == "gemini":
            raise ProviderConfigurationError("GOOGLE_API_KEY is not set")
        return FakeProvider(provider, model) if provider != "azure_openai" else good

    monkeypatch.setattr(factory, "create_llm", fake_create)
    factory._cached.cache_clear()
    factory._chain.cache_clear()
    llm = factory._chain(("anthropic", "claude-opus-5-5"), (("gemini", "g"), ("azure_openai", "gpt-4.1")))
    assert isinstance(llm, FallbackLLM)
    assert [(p.name, p.model) for p in llm.providers] == [("anthropic", "claude-opus-5-5"), ("azure_openai", "gpt-4.1")]
    factory._cached.cache_clear()
    factory._chain.cache_clear()


def test_model_price_matches_dated_model_ids(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import get_settings
    from app.generation.llm_base import model_price

    s = get_settings()
    monkeypatch.setattr(s, "model_pricing", {"gpt-4.1": {"input": 2.0, "output": 8.0}, "gpt-4.1-mini": {"input": 0.4}})
    assert model_price("gpt-4.1-2025-04-14") == {"input": 2.0, "output": 8.0}
    assert model_price("gpt-4.1-mini-2025-04-14") == {"input": 0.4}  # longest prefix wins
    assert model_price("gemini-2.5-flash") is None


async def test_request_specific_rejection_falls_back_without_opening_circuit() -> None:
    from app.utils.errors import ProviderRequestRejectedError

    primary = FakeProvider("azure_openai", "gpt-4.1", error=ProviderRequestRejectedError("400 for this prompt"))
    backup = FakeProvider("gemini", "g")
    llm = chain(primary, backup, threshold=1)
    for _ in range(3):
        assert (await llm.complete("sys", MSG)).provider == "gemini"
    assert primary.calls == 3  # never skipped: one bad request does not mark the provider down


async def test_content_filter_block_is_a_refusal() -> None:
    import httpx
    import openai

    from app.generation.providers.openai_provider import OpenAIProvider

    request = httpx.Request("POST", "https://example.invalid/v1/chat/completions")
    response = httpx.Response(400, request=request, json={"error": {"code": "content_filter", "message": "filtered"}})
    err = openai.BadRequestError("filtered", response=response, body={"code": "content_filter", "message": "filtered"})

    class Client:
        class chat:
            class completions:
                @staticmethod
                async def create(**_: object) -> None:
                    raise err

    from app.config import get_settings

    provider = OpenAIProvider(get_settings(), "gpt-4.1", client=Client())  # type: ignore[arg-type]
    backup = FakeProvider("gemini", "g")
    with pytest.raises(ProviderRefusalError, match="content filter"):
        await chain(provider, backup).complete("sys", MSG)
    assert backup.calls == 0
