"""Tracing helpers: OpenTelemetry spans + LangSmith environment wiring."""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from opentelemetry import trace

from app.config import Settings

tracer = trace.get_tracer("grounded-rag")


def configure_tracing(settings: Settings) -> None:
    if settings.langsmith_tracing and settings.langsmith_api_key:
        # LangGraph/langchain-core pick these up and trace every node run.
        os.environ.setdefault("LANGSMITH_TRACING", "true")
        os.environ.setdefault("LANGSMITH_API_KEY", settings.langsmith_api_key.get_secret_value())
        os.environ.setdefault("LANGSMITH_PROJECT", settings.langsmith_project)
    if settings.otel_enabled:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, ConsoleSpanExporter

        provider = TracerProvider(resource=Resource.create({"service.name": settings.otel_service_name}))
        exporter: Any
        try:  # OTLP exporter is optional
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            exporter = OTLPSpanExporter()
        except ImportError:
            exporter = ConsoleSpanExporter()
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)


@contextmanager
def timed_span(name: str, timings: dict[str, int] | None = None, **attrs: Any) -> Iterator[Any]:
    start = time.perf_counter()
    with tracer.start_as_current_span(name) as span:
        for k, v in attrs.items():
            if v is not None:
                span.set_attribute(k, v if isinstance(v, (str, int, float, bool)) else str(v))
        try:
            yield span
        finally:
            elapsed = int((time.perf_counter() - start) * 1000)
            span.set_attribute("duration_ms", elapsed)
            if timings is not None:
                timings[name] = timings.get(name, 0) + elapsed
