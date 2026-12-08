"""Embedding provider abstraction: Hugging Face/BGE (local), OpenAI, Azure OpenAI, Ollama."""

from __future__ import annotations

import asyncio
import threading
from abc import ABC, abstractmethod
from functools import lru_cache
from typing import Any

import httpx
from tenacity import AsyncRetrying, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.config import EmbeddingProviderName, Settings, get_settings
from app.utils.errors import ProviderConfigurationError, ProviderError
from app.utils.logging import get_logger

log = get_logger(__name__)


class EmbeddingProvider(ABC):
    model_name: str
    dimension: int

    @abstractmethod
    async def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    @abstractmethod
    async def embed_query(self, text: str) -> list[float]: ...

    def _check_dim(self, vectors: list[list[float]]) -> list[list[float]]:
        for v in vectors:
            if len(v) != self.dimension:
                raise ProviderConfigurationError(
                    f"Embedding model '{self.model_name}' returned dimension {len(v)}, "
                    f"but EMBEDDING_DIM={self.dimension}. Update EMBEDDING_DIM and re-run migrations."
                )
        return vectors


class HuggingFaceEmbeddings(EmbeddingProvider):
    """sentence-transformers models, including the BGE family (normalised vectors)."""

    _lock = threading.Lock()

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.model_name = settings.embedding_model
        self.dimension = settings.embedding_dim
        self.batch_size = settings.embedding_batch_size
        is_bge = "bge" in self.model_name.lower()
        self.query_instruction = settings.embedding_query_instruction if is_bge else ""
        self._model: Any = None

    def _load(self) -> Any:
        if self._model is None:
            with self._lock:
                if self._model is None:
                    try:
                        from sentence_transformers import SentenceTransformer
                    except ImportError as exc:
                        raise ProviderConfigurationError(
                            "sentence-transformers is not installed (pip install -r requirements-ml.txt)"
                        ) from exc
                    cache = str(self.settings.model_cache_dir) if self.settings.model_cache_dir else None
                    log.info("loading_embedding_model", model=self.model_name)
                    self._model = SentenceTransformer(
                        self.model_name, device=self.settings.model_device, cache_folder=cache
                    )
        return self._model

    def _encode(self, texts: list[str]) -> list[list[float]]:
        model = self._load()
        vectors = model.encode(texts, batch_size=self.batch_size, normalize_embeddings=True, show_progress_bar=False)
        return [v.tolist() for v in vectors]

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return self._check_dim(await asyncio.to_thread(self._encode, texts))

    async def embed_query(self, text: str) -> list[float]:
        vectors = await asyncio.to_thread(self._encode, [self.query_instruction + text])
        return self._check_dim(vectors)[0]


class OpenAIEmbeddings(EmbeddingProvider):
    def __init__(self, settings: Settings, azure: bool = False) -> None:
        self.settings = settings
        self.model_name = settings.embedding_model
        self.dimension = settings.embedding_dim
        self.batch_size = max(1, min(settings.embedding_batch_size, 2048))
        if azure:
            from openai import AsyncAzureOpenAI

            if not (settings.azure_openai_api_key and settings.azure_openai_endpoint):
                raise ProviderConfigurationError("AZURE_OPENAI_API_KEY / AZURE_OPENAI_ENDPOINT not set")
            self.client: Any = AsyncAzureOpenAI(
                api_key=settings.azure_openai_api_key.get_secret_value(),
                azure_endpoint=settings.azure_openai_endpoint,
                api_version=settings.azure_openai_api_version,
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )
            self.deployment = settings.azure_openai_embedding_deployment or self.model_name
        else:
            from openai import AsyncOpenAI

            if not settings.openai_api_key:
                raise ProviderConfigurationError("OPENAI_API_KEY not set")
            self.client = AsyncOpenAI(
                api_key=settings.openai_api_key.get_secret_value(),
                base_url=settings.openai_base_url,
                timeout=settings.llm_timeout_seconds,
                max_retries=settings.llm_max_retries,
            )
            self.deployment = self.model_name

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        import openai

        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            try:
                kwargs: dict[str, Any] = {"model": self.deployment, "input": batch}
                if self.model_name.startswith("text-embedding-3"):
                    kwargs["dimensions"] = self.dimension
                resp = await self.client.embeddings.create(**kwargs)
            except openai.APIError as exc:
                raise ProviderError(f"Embedding provider error: {exc}") from exc
            out.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
        return self._check_dim(out)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts) if texts else []

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text]))[0]


class OllamaEmbeddings(EmbeddingProvider):
    def __init__(self, settings: Settings) -> None:
        self.model_name = settings.embedding_model
        self.dimension = settings.embedding_dim
        self.base_url = settings.ollama_base_url.rstrip("/")
        self.timeout = settings.llm_timeout_seconds
        self.batch_size = settings.embedding_batch_size
        self.retries = settings.llm_max_retries + 1

    async def _embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            for i in range(0, len(texts), self.batch_size):
                batch = texts[i : i + self.batch_size]
                async for attempt in AsyncRetrying(
                    stop=stop_after_attempt(self.retries),
                    wait=wait_exponential(min=1, max=10),
                    retry=retry_if_exception_type(httpx.TransportError),
                    reraise=True,
                ):
                    with attempt:
                        try:
                            resp = await client.post(
                                f"{self.base_url}/api/embed",
                                json={"model": self.model_name, "input": batch},
                            )
                            resp.raise_for_status()
                        except httpx.HTTPStatusError as exc:
                            raise ProviderError(f"Ollama embedding error: {exc}") from exc
                out.extend(resp.json()["embeddings"])
        return self._check_dim(out)

    async def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return await self._embed(texts) if texts else []

    async def embed_query(self, text: str) -> list[float]:
        return (await self._embed([text]))[0]


@lru_cache
def _cached_provider(name: str) -> EmbeddingProvider:
    settings = get_settings()
    match EmbeddingProviderName(name):
        case EmbeddingProviderName.HUGGINGFACE:
            return HuggingFaceEmbeddings(settings)
        case EmbeddingProviderName.OPENAI:
            return OpenAIEmbeddings(settings)
        case EmbeddingProviderName.AZURE_OPENAI:
            return OpenAIEmbeddings(settings, azure=True)
        case EmbeddingProviderName.OLLAMA:
            return OllamaEmbeddings(settings)
    raise ProviderConfigurationError(f"Unknown embedding provider {name}")


def get_embedding_provider() -> EmbeddingProvider:
    return _cached_provider(get_settings().embedding_provider.value)
