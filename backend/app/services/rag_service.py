"""RAG query service: runs the LangGraph pipeline with caching, timeouts and persistence."""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.generation.llm_base import UsageTracker, usage_ctx
from app.models import (
    ClaimEvidence,
    Conversation,
    GeneratedClaim,
    Message,
    RetrievalLog,
    VerificationResult,
    Workspace,
)
from app.schemas.rag import RAGResponse, RetrievedChunk, SearchFilters
from app.services.cache import cache_key, get_cached, set_cached
from app.services.container import build_rag_dependencies
from app.utils.errors import AppError, NotFoundError
from app.utils.logging import get_logger
from app.utils.metrics import RAG_QUERIES
from app.workflows.rag_graph import build_rag_graph
from app.workflows.state import EventCallback, RAGState

log = get_logger(__name__)


class PipelineTimeoutError(AppError):
    status_code = 504
    code = "pipeline_timeout"


@dataclass
class PipelineResult:
    response: RAGResponse
    context: list[RetrievedChunk]
    retrieved: list[RetrievedChunk]
    total_ms: int


class RAGService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = get_settings()

    async def run_pipeline(
        self,
        workspace_id: uuid.UUID,
        question: str,
        *,
        history: list[dict[str, str]] | None = None,
        filters: SearchFilters | None = None,
        on_event: EventCallback | None = None,
        trace_metadata: dict[str, Any] | None = None,
    ) -> PipelineResult:
        deps = build_rag_dependencies(self.session, on_event)
        tracker = UsageTracker()
        token = usage_ctx.set(tracker)
        start = time.perf_counter()
        initial: RAGState = {
            "question": question,
            "history": history or [],
            "workspace_id": workspace_id,
            "filters": filters,
            "timings": {},
        }
        try:
            final: RAGState = await asyncio.wait_for(
                build_rag_graph().ainvoke(
                    initial,
                    config={
                        "configurable": {"deps": deps},
                        "recursion_limit": 60,
                        "run_name": "grounded_rag_query",
                        "tags": ["rag"],
                        "metadata": {"workspace_id": str(workspace_id), **(trace_metadata or {})},
                    },
                ),
                timeout=self.settings.pipeline_timeout_seconds,
            )
        except TimeoutError as exc:
            raise PipelineTimeoutError(
                f"The RAG pipeline exceeded {self.settings.pipeline_timeout_seconds:.0f}s"
            ) from exc
        finally:
            usage_ctx.reset(token)
        total_ms = int((time.perf_counter() - start) * 1000)
        response = final["response"]
        response.usage = tracker.as_dict()
        response.timings_ms = {**(final.get("timings") or {}), "total": total_ms}
        RAG_QUERIES.labels(response.confidence.value, response.verification_status.value).inc()
        return PipelineResult(
            response=response,
            context=final.get("context", []),
            retrieved=final.get("retrieved", []),
            total_ms=total_ms,
        )

    async def answer(
        self,
        *,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID,
        question: str,
        conversation_id: uuid.UUID | None = None,
        filters: SearchFilters | None = None,
        use_cache: bool = True,
        on_event: EventCallback | None = None,
    ) -> RAGResponse:
        conversation = await self._get_or_create_conversation(workspace_id, user_id, conversation_id, question)
        history = await self._history(conversation.id) if conversation_id else []

        workspace = await self.session.get(Workspace, workspace_id)
        corpus_version = workspace.corpus_version if workspace else 0
        key = cache_key(workspace_id, corpus_version, question, history, filters)

        result: PipelineResult | None = None
        response: RAGResponse | None = None
        if use_cache and self.settings.cache_enabled:
            response = await get_cached(key)
            if response is not None:
                response.cached = True
                log.info("rag_cache_hit", workspace_id=str(workspace_id))
        if response is None:
            result = await self.run_pipeline(
                workspace_id,
                question,
                history=history,
                filters=filters,
                on_event=on_event,
                trace_metadata={"user_id": str(user_id), "conversation_id": str(conversation.id)},
            )
            response = result.response

        await self._persist(conversation, user_id, workspace_id, question, response, result)
        # Answers flagged for human review are never cached: a reviewer may correct them.
        if result is not None and use_cache and self.settings.cache_enabled and not response.needs_human_review:
            await set_cached(key, response)
        return response

    async def _get_or_create_conversation(
        self,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        question: str,
    ) -> Conversation:
        if conversation_id:
            conv = await self.session.scalar(
                select(Conversation).where(
                    Conversation.id == conversation_id,
                    Conversation.workspace_id == workspace_id,
                    Conversation.user_id == user_id,
                )
            )
            if conv is None:
                raise NotFoundError("Conversation not found")
            return conv
        conv = Conversation(workspace_id=workspace_id, user_id=user_id, title=question[:120])
        self.session.add(conv)
        await self.session.flush()
        return conv

    async def _history(self, conversation_id: uuid.UUID) -> list[dict[str, str]]:
        rows = await self.session.scalars(
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.desc())
            .limit(6)
        )
        return [{"role": m.role, "content": m.content} for m in reversed(list(rows))]

    async def _persist(
        self,
        conversation: Conversation,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        question: str,
        response: RAGResponse,
        result: PipelineResult | None,
    ) -> None:
        self.session.add(Message(conversation_id=conversation.id, role="user", content=question, payload={}))
        assistant = Message(
            conversation_id=conversation.id,
            role="assistant",
            content=response.answer,
            confidence=response.confidence.value,
            verification_status=response.verification_status.value,
            faithfulness_score=response.faithfulness_score,
            payload={},
        )
        self.session.add(assistant)
        await self.session.flush()

        verification = VerificationResult(
            workspace_id=workspace_id,
            message_id=assistant.id,
            question=question,
            answer=response.answer,
            faithfulness_score=response.faithfulness_score,
            is_grounded=response.is_grounded,
            status=response.verification_status.value,
            confidence=response.confidence.value,
            regenerations=response.regenerations,
            needs_human_review=response.needs_human_review,
            verifier_model=f"{self.settings.effective_verifier_provider}:{self.settings.effective_verifier_model}",
            details={
                "conflicts": [c.model_dump(mode="json") for c in response.conflicts],
                "cached": response.cached,
                "usage": response.usage,
            },
        )
        self.session.add(verification)
        await self.session.flush()
        for claim in response.claims:
            gc = GeneratedClaim(
                verification_id=verification.id,
                claim_text=claim.claim,
                status=claim.status.value,
                reasoning=claim.reasoning,
            )
            self.session.add(gc)
            await self.session.flush()
            for ev in claim.evidence:
                self.session.add(
                    ClaimEvidence(
                        claim_id=gc.id,
                        chunk_id=ev.chunk_id,
                        document_id=ev.document_id,
                        page_number=ev.page_number,
                        evidence_text=ev.evidence,
                        relation=ev.relation,
                        quote_verified=ev.quote_verified,
                    )
                )
        if result is not None:
            self.session.add(
                RetrievalLog(
                    workspace_id=workspace_id,
                    user_id=user_id,
                    message_id=assistant.id,
                    query=question,
                    transformed_queries=response.transformed_queries,
                    results=[
                        {
                            "chunk_id": str(c.chunk_id),
                            "document_id": str(c.document_id),
                            "filename": c.filename,
                            "rerank_score": c.rerank_score,
                            "fused_score": c.fused_score,
                        }
                        for c in result.context
                    ],
                    top_score=max((c.relevance for c in result.context), default=None),
                    latency_ms=response.timings_ms.get("rag.retrieval", 0),
                )
            )
        response.conversation_id = conversation.id
        response.message_id = assistant.id
        response.verification_id = verification.id
        assistant.payload = response.model_dump(mode="json")
        conversation.updated_at = assistant.created_at
        await self.session.commit()
