"""Provider fallback chain with a per-provider circuit breaker.

``FallbackLLM`` wraps an ordered list of providers (primary first). A call goes
to the first provider whose circuit is closed. On ``ProviderError`` or
``ProviderConfigurationError`` (outage, invalid key, exhausted quota/credit),
the next provider is tried. The usage tracker and metrics then record the
provider and model that actually answered.

A provider that fails ``LLM_FALLBACK_FAILURE_THRESHOLD`` calls in a row is
skipped for ``LLM_FALLBACK_COOLDOWN_SECONDS``. Without this, every LLM call in
a query (rewrite, generation, claims, verification, ...) would pay a failed
round trip to a provider that is known to be down. After the cooldown, one
call is let through to probe it again; a success closes the circuit.

Refusals (``ProviderRefusalError``, including content-filter blocks) are
re-raised immediately. A model or provider declining a request is a decision,
not an outage, and is not routed around. A request-specific rejection
(``ProviderRequestRejectedError``, an HTTP 400 for this prompt) is retried on
the next provider but does not count toward the circuit breaker.
"""

from __future__ import annotations

import threading
import time
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from typing import Any

from app.generation.llm_base import LLMMessage, LLMProvider, LLMResult
from app.utils.errors import (
    ProviderConfigurationError,
    ProviderError,
    ProviderRefusalError,
    ProviderRequestRejectedError,
)
from app.utils.logging import get_logger

log = get_logger(__name__)

_FALLBACK_ERRORS = (ProviderError, ProviderConfigurationError)


@dataclass
class _Circuit:
    failures: int = 0
    open_until: float = 0.0


class CircuitRegistry:
    """Circuit state per (provider, model), shared by every chain in the process,
    so the generator and verifier chains agree on which provider is down."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._circuits: dict[tuple[str, str], _Circuit] = {}

    def is_open(self, key: tuple[str, str]) -> bool:
        with self._lock:
            c = self._circuits.get(key)
            return c is not None and self._clock() < c.open_until

    def record_success(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._circuits.pop(key, None)

    def record_failure(self, key: tuple[str, str], threshold: int, cooldown: float) -> bool:
        """Count a failure; return True if this failure opened the circuit."""
        with self._lock:
            c = self._circuits.setdefault(key, _Circuit())
            c.failures += 1
            if c.failures >= threshold and self._clock() >= c.open_until:
                c.open_until = self._clock() + cooldown
                c.failures = 0
                return True
            return False

    def reset(self) -> None:
        with self._lock:
            self._circuits.clear()


circuits = CircuitRegistry()


def _key(p: LLMProvider) -> tuple[str, str]:
    return (p.name, p.model)


class FallbackLLM(LLMProvider):
    def __init__(
        self,
        providers: list[LLMProvider],
        *,
        failure_threshold: int,
        cooldown_seconds: float,
        registry: CircuitRegistry | None = None,
    ) -> None:
        if not providers:
            raise ValueError("FallbackLLM needs at least one provider")
        self.providers = providers
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self.registry = registry or circuits
        self.name = providers[0].name
        self.model = providers[0].model

    def _order(self) -> list[LLMProvider]:
        """Closed circuits first, in configured order. If every circuit is open,
        try all of them anyway rather than failing without a single attempt."""
        available = [p for p in self.providers if not self.registry.is_open(_key(p))]
        return available or list(self.providers)

    def _failed(self, p: LLMProvider, exc: Exception, has_next: bool) -> None:
        # A rejection of this one request says nothing about the provider's health.
        opened = (
            False
            if isinstance(exc, ProviderRequestRejectedError)
            else self.registry.record_failure(_key(p), self.failure_threshold, self.cooldown_seconds)
        )
        log.warning(
            "llm_provider_failed",
            provider=p.name,
            model=p.model,
            error=str(exc)[:300],
            falling_back=has_next,
            circuit_opened=opened,
        )

    async def complete(
        self,
        system: str,
        messages: list[LLMMessage],
        *,
        max_tokens: int | None = None,
        json_schema: dict[str, Any] | None = None,
        purpose: str = "generic",
    ) -> LLMResult:
        order = self._order()
        last: Exception | None = None
        for i, p in enumerate(order):
            try:
                # Delegate to the provider's own complete() so usage and metrics
                # are attributed to the provider that actually answered.
                result = await p.complete(
                    system, messages, max_tokens=max_tokens, json_schema=json_schema, purpose=purpose
                )
            except ProviderRefusalError:
                raise
            except _FALLBACK_ERRORS as exc:
                last = exc
                self._failed(p, exc, has_next=i + 1 < len(order))
                continue
            self.registry.record_success(_key(p))
            if p is not self.providers[0]:
                log.info("llm_fallback_used", provider=p.name, model=p.model, purpose=purpose)
            return result
        assert last is not None
        if len(order) > 1:
            raise ProviderError(f"All LLM providers failed; last error: {last}") from last
        raise last

    async def _complete(
        self,
        system: str,
        messages: list[LLMMessage],
        *,
        max_tokens: int,
        json_schema: dict[str, Any] | None,
    ) -> LLMResult:  # pragma: no cover - complete() is overridden
        raise NotImplementedError

    async def stream(
        self, system: str, messages: list[LLMMessage], *, max_tokens: int | None = None
    ) -> AsyncIterator[str]:
        """Falls back only if a provider fails before its first token: once text
        has been sent to the client, switching provider would splice two answers."""
        order = self._order()
        last: Exception | None = None
        for i, p in enumerate(order):
            started = False
            try:
                async for token in p.stream(system, messages, max_tokens=max_tokens):
                    started = True
                    yield token
            except ProviderRefusalError:
                raise
            except _FALLBACK_ERRORS as exc:
                last = exc
                self._failed(p, exc, has_next=not started and i + 1 < len(order))
                if started:
                    raise
                continue
            self.registry.record_success(_key(p))
            return
        assert last is not None
        if len(order) > 1:
            raise ProviderError(f"All LLM providers failed; last error: {last}") from last
        raise last
