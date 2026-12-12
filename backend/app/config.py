"""Application configuration.

Every tunable (providers, model names, thresholds, limits) is loaded from the
environment / ``.env`` so nothing is hard-coded in the services. Secrets use
``SecretStr`` so they never appear in logs or reprs.
"""

from __future__ import annotations

import json
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class LLMProviderName(StrEnum):
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    AZURE_OPENAI = "azure_openai"
    GEMINI = "gemini"
    OLLAMA = "ollama"
    OPENROUTER = "openrouter"


class EmbeddingProviderName(StrEnum):
    HUGGINGFACE = "huggingface"  # BGE / any sentence-transformers model
    OPENAI = "openai"
    AZURE_OPENAI = "azure_openai"
    OLLAMA = "ollama"


class RerankerProviderName(StrEnum):
    CROSS_ENCODER = "cross_encoder"
    NONE = "none"


class ChunkingStrategy(StrEnum):
    FIXED = "fixed"
    RECURSIVE = "recursive"
    SEMANTIC = "semantic"
    STRUCTURE = "structure"


class DistanceMetric(StrEnum):
    COSINE = "cosine"
    L2 = "l2"
    INNER_PRODUCT = "inner_product"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # ---- Application ----
    app_name: str = "Grounded RAG"
    environment: str = "development"
    debug: bool = False
    api_prefix: str = "/api/v1"
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=lambda: ["http://localhost:3000"])
    log_level: str = "INFO"
    log_json: bool = True

    # ---- Database ----
    database_url: str = "postgresql+asyncpg://rag:rag@localhost:5434/rag"
    sync_database_url: str = "postgresql+psycopg://rag:rag@localhost:5434/rag"
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_timeout: int = 30
    db_echo: bool = False

    # ---- Redis / Celery ----
    redis_url: str = "redis://localhost:6380/0"
    celery_broker_url: str = "redis://localhost:6380/1"
    celery_result_backend: str = "redis://localhost:6380/2"
    celery_task_always_eager: bool = False

    # ---- Security ----
    jwt_secret: SecretStr = SecretStr("")
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60
    rate_limit_per_minute: int = 60
    rate_limit_chat_per_minute: int = 20
    rate_limit_register_per_hour: int = 10  # per IP
    rate_limit_login_per_5min: int = 10  # per account (IP limit is 3x)
    password_min_length: int = 10

    # ---- Uploads ----
    upload_dir: Path = Path("./data/uploads")
    max_upload_mb: int = 50
    allowed_extensions: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [".pdf", ".docx", ".txt", ".csv", ".md", ".markdown"]
    )

    # ---- OCR ----
    ocr_enabled: bool = True
    tesseract_cmd: str | None = None
    ocr_language: str = "eng"
    ocr_min_chars_per_page: int = 25
    ocr_dpi: int = 300

    # ---- Chunking ----
    chunk_strategy: ChunkingStrategy = ChunkingStrategy.STRUCTURE
    chunk_size: int = 1000  # characters
    chunk_overlap: int = 150
    semantic_breakpoint_percentile: float = 90.0

    # ---- Embeddings ----
    embedding_provider: EmbeddingProviderName = EmbeddingProviderName.HUGGINGFACE
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_dim: int = 384
    embedding_batch_size: int = 32
    embedding_query_instruction: str = "Represent this sentence for searching relevant passages: "
    model_cache_dir: Path | None = None
    model_device: str = "cpu"

    # ---- Reranking ----
    reranker_provider: RerankerProviderName = RerankerProviderName.CROSS_ENCODER
    reranker_model: str = "BAAI/bge-reranker-base"
    reranker_batch_size: int = 16

    # ---- LLM providers ----
    llm_provider: LLMProviderName = LLMProviderName.ANTHROPIC
    llm_model: str = "claude-opus-5-5"
    # Independent verifier: may be a different provider/model from the generator.
    verifier_provider: LLMProviderName | None = None
    verifier_model: str | None = None
    # Provider fallback chain, tried in order when the primary fails (outage, auth, quota/billing).
    # Entries are "provider:model", e.g. "azure_openai:gpt-4.1,gemini:gemini-2.5-flash".
    # Refusals are never routed to a fallback. Empty = no fallback.
    llm_fallbacks: Annotated[list[str], NoDecode] = Field(default_factory=list)
    # Verifier chain; None = same as llm_fallbacks.
    verifier_fallbacks: Annotated[list[str] | None, NoDecode] = None
    # A provider that fails this many calls in a row is skipped for the cooldown period.
    llm_fallback_failure_threshold: int = Field(default=2, ge=1)
    llm_fallback_cooldown_seconds: float = Field(default=300.0, ge=0)
    llm_timeout_seconds: float = 120.0
    llm_max_retries: int = 2
    llm_max_output_tokens: int = 8000
    llm_effort: str = "medium"  # Anthropic effort: low|medium|high|xhigh|max
    llm_temperature: float = 0.0  # used by providers that accept sampling params
    anthropic_refusal_fallback: bool = True

    anthropic_api_key: SecretStr | None = None
    openai_api_key: SecretStr | None = None
    openai_base_url: str | None = None
    google_api_key: SecretStr | None = None
    azure_openai_api_key: SecretStr | None = None
    azure_openai_endpoint: str | None = None
    azure_openai_api_version: str = "2024-10-21"
    azure_openai_deployment: str | None = None
    azure_openai_embedding_deployment: str | None = None
    ollama_base_url: str = "http://localhost:11434"
    openrouter_api_key: SecretStr | None = None
    openrouter_base_url: str = "https://openrouter.ai/api/v1"

    # USD per 1M tokens: {"model": {"input": x, "output": y}}
    model_pricing: dict[str, dict[str, float]] = Field(
        default_factory=lambda: {
            "claude-opus-5-5": {"input": 4.0, "output": 20.0},
            "claude-sonnet-5-5": {"input": 2.0, "output": 10.0},
            "claude-haiku-5-5": {"input": 0.10, "output": 0.50},
        }
    )

    # Load embedding + reranker models at startup (readiness waits for them).
    preload_models: bool = True

    # ---- Retrieval ----
    vector_top_k: int = 30
    keyword_top_k: int = 30
    rrf_k: int = 60
    # How many fused candidates the cross-encoder scores. Rerank cost is linear in
    # this (CPU: roughly 0.1-0.35 s per candidate). RRF order is already good, so
    # scoring the head of the list loses little recall.
    rerank_candidates: int = Field(default=20, ge=1)
    rerank_top_n: int = 8
    distance_metric: DistanceMetric = DistanceMetric.COSINE
    multi_query_count: int = 3
    bm25_k1: float = 1.2
    bm25_b: float = 0.75
    fts_language: str = "english"
    compression_enabled: bool = True
    compression_min_similarity: float = 0.35
    compression_max_sentences: int = 12

    # ---- Confidence / hallucination thresholds ----
    # Reranker scores are NOT calibrated probabilities; tune these against
    # the evaluation set (see docs/EVALUATION.md).
    min_relevance_score: float = 0.20
    strong_relevance_score: float = 0.50
    min_supporting_chunks: int = 1
    high_confidence_faithfulness: float = 0.90
    low_confidence_faithfulness: float = 0.50
    evidence_quote_min_ratio: float = 0.85
    max_regenerations: int = 2
    max_query_rewrites: int = 1
    pipeline_timeout_seconds: float = 240.0
    contradiction_detection_enabled: bool = True
    conflict_resolution_by_priority: bool = False

    # ---- Cache ----
    cache_enabled: bool = True
    cache_ttl_seconds: int = 3600

    # ---- Observability ----
    langsmith_tracing: bool = False
    langsmith_api_key: SecretStr | None = None
    langsmith_project: str = "grounded-rag"
    otel_enabled: bool = False
    otel_service_name: str = "grounded-rag-api"

    @field_validator("cors_origins", "allowed_extensions", "llm_fallbacks", "verifier_fallbacks", mode="before")
    @classmethod
    def _split_csv(cls, v: Any) -> Any:
        if isinstance(v, str):
            if v.strip().startswith("["):
                return json.loads(v)
            return [item.strip() for item in v.split(",") if item.strip()]
        return v

    @field_validator("model_pricing", mode="before")
    @classmethod
    def _parse_pricing(cls, v: Any) -> Any:
        if isinstance(v, str):
            return json.loads(v)
        return v

    @model_validator(mode="after")
    def _validate(self) -> Settings:
        secret = self.jwt_secret.get_secret_value()
        if self.environment == "production" and len(secret) < 32:
            raise ValueError("JWT_SECRET must be set to >= 32 characters in production")
        if not secret:
            # Development convenience only: a random per-process secret.
            import secrets

            self.jwt_secret = SecretStr(secrets.token_urlsafe(48))
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError("CHUNK_OVERLAP must be smaller than CHUNK_SIZE")
        if not 0 <= self.low_confidence_faithfulness <= self.high_confidence_faithfulness <= 1:
            raise ValueError("Faithfulness thresholds must satisfy 0 <= low <= high <= 1")
        return self

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @field_validator("llm_fallbacks", "verifier_fallbacks", mode="after")
    @classmethod
    def _check_fallbacks(cls, v: list[str] | None) -> list[str] | None:
        for entry in v or []:
            provider, sep, model = entry.partition(":")
            if not sep or not model.strip():
                raise ValueError(f"Fallback entry {entry!r} must be 'provider:model'")
            LLMProviderName(provider.strip())  # raises on unknown provider
        return v

    @property
    def effective_verifier_fallbacks(self) -> list[str]:
        return self.llm_fallbacks if self.verifier_fallbacks is None else self.verifier_fallbacks

    @property
    def effective_verifier_provider(self) -> LLMProviderName:
        return self.verifier_provider or self.llm_provider

    @property
    def effective_verifier_model(self) -> str:
        return self.verifier_model or self.llm_model


@lru_cache
def get_settings() -> Settings:
    return Settings()
