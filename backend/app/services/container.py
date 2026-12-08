"""Dependency wiring: builds pipeline components from settings (single place)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.generation.answer_generator import AnswerGenerator
from app.generation.llm_factory import get_generator_llm, get_verifier_llm
from app.ingestion.embeddings.providers import get_embedding_provider
from app.retrieval.compression import ContextualCompressor
from app.retrieval.hybrid_search import HybridSearch
from app.retrieval.keyword_search import KeywordSearch
from app.retrieval.query_rewriter import QueryRewriter
from app.retrieval.reranker import get_reranker
from app.retrieval.vector_search import VectorSearch
from app.verification.contradiction_detector import ContradictionDetector
from app.verification.service import AnswerVerifier
from app.workflows.state import EventCallback, RAGDependencies


def build_hybrid_search(session: AsyncSession) -> HybridSearch:
    embedder = get_embedding_provider()
    return HybridSearch(VectorSearch(session, embedder), KeywordSearch(session))


def build_verifier() -> AnswerVerifier:
    return AnswerVerifier(get_verifier_llm(), get_embedding_provider())


def build_rag_dependencies(session: AsyncSession, on_event: EventCallback | None = None) -> RAGDependencies:
    settings = get_settings()
    embedder = get_embedding_provider()
    generator_llm = get_generator_llm()
    verifier_llm = get_verifier_llm()
    return RAGDependencies(
        search=build_hybrid_search(session),
        reranker=get_reranker(),
        compressor=ContextualCompressor(embedder) if settings.compression_enabled else None,
        rewriter=QueryRewriter(generator_llm),
        generator=AnswerGenerator(generator_llm),
        verifier=AnswerVerifier(verifier_llm, embedder),
        contradiction=ContradictionDetector(verifier_llm) if settings.contradiction_detection_enabled else None,
        on_event=on_event,
    )
