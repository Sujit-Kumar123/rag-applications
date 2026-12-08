"""Native RAG metrics (retrieval, generation, operational)."""

from __future__ import annotations

import statistics
from typing import Any

import numpy as np
from pydantic import BaseModel

from app.generation.llm_base import LLMMessage, LLMProvider
from app.ingestion.embeddings.providers import EmbeddingProvider
from app.schemas.rag import ClaimStatus, ConfidenceLevel, RAGResponse, RetrievedChunk, VerificationStatus
from app.utils.text import token_f1

# ---------------------------------------------------------------- retrieval


def hit_rate(ranked_sources: list[str], expected: list[str]) -> float | None:
    if not expected:
        return None
    return 1.0 if any(s in expected for s in ranked_sources) else 0.0


def reciprocal_rank(ranked_sources: list[str], expected: list[str]) -> float | None:
    if not expected:
        return None
    for i, s in enumerate(ranked_sources, start=1):
        if s in expected:
            return 1.0 / i
    return 0.0


def context_precision(ranked_sources: list[str], expected: list[str]) -> float | None:
    """Average precision over the ranked context (relevant = chunk from an expected source)."""
    if not expected or not ranked_sources:
        return None if not expected else 0.0
    hits, total = 0, 0.0
    for i, s in enumerate(ranked_sources, start=1):
        if s in expected:
            hits += 1
            total += hits / i
    return total / hits if hits else 0.0


def context_recall(ranked_sources: list[str], expected: list[str]) -> float | None:
    if not expected:
        return None
    return len(set(expected) & set(ranked_sources)) / len(set(expected))


# --------------------------------------------------------------- generation


def _cos(a: list[float], b: list[float]) -> float:
    va, vb = np.array(a), np.array(b)
    return float(va @ vb / (np.linalg.norm(va) * np.linalg.norm(vb) + 1e-9))


async def answer_relevancy(embedder: EmbeddingProvider, question: str, answer: str) -> float:
    q = await embedder.embed_query(question)
    (a,) = await embedder.embed_documents([answer])
    return max(0.0, _cos(q, a))


class CorrectnessJudgement(BaseModel):
    score: float
    reasoning: str


CORRECTNESS_SYSTEM = """You grade an answer against a reference (ground-truth) answer.
Score from 0.0 to 1.0: 1.0 = all key facts of the reference are present and nothing contradicts it; \
0.5 = partially correct or incomplete; 0.0 = wrong, contradicts the reference, or missing. Extra \
correct detail is fine; invented facts that contradict the reference lower the score. Reply with JSON only."""


async def answer_correctness(llm: LLMProvider, question: str, answer: str, reference: str) -> dict[str, Any]:
    judgement = await llm.complete_structured(
        CORRECTNESS_SYSTEM,
        [
            LLMMessage(
                "user",
                f"<question>{question}</question>\n<reference>{reference}</reference>\n<answer>{answer}</answer>",
            )
        ],
        CorrectnessJudgement,
        max_tokens=1000,
        purpose="eval_correctness",
    )
    return {
        "llm_score": max(0.0, min(1.0, judgement.score)),
        "token_f1": round(token_f1(answer, reference), 4),
        "reasoning": judgement.reasoning,
    }


def contextual_relevancy(context: list[RetrievedChunk], min_score: float) -> float | None:
    if not context:
        return None
    return sum(1 for c in context if c.relevance >= min_score) / len(context)


def has_hallucination(response: RAGResponse) -> bool:
    return any(c.status in (ClaimStatus.UNSUPPORTED, ClaimStatus.CONTRADICTED) for c in response.claims)


def is_abstention(response: RAGResponse) -> bool:
    return response.confidence == ConfidenceLevel.NONE or response.verification_status in (
        VerificationStatus.INSUFFICIENT_EVIDENCE,
        VerificationStatus.REJECTED,
    )


# ----------------------------------------------------------------- aggregate


def mean(values: list[float | None]) -> float | None:
    vals = [v for v in values if v is not None]
    return round(statistics.fmean(vals), 4) if vals else None


def aggregate(items: list[dict[str, Any]]) -> dict[str, Any]:
    m = [i["metrics"] for i in items]
    answered = [i for i in items if not i["metrics"].get("abstained")]
    return {
        "retrieval": {
            "context_precision": mean([x.get("context_precision") for x in m]),
            "context_recall": mean([x.get("context_recall") for x in m]),
            "hit_rate": mean([x.get("hit_rate") for x in m]),
            "mrr": mean([x.get("reciprocal_rank") for x in m]),
            "retrieval_relevance": mean([x.get("retrieval_relevance") for x in m]),
        },
        "generation": {
            "faithfulness": mean([i["metrics"].get("faithfulness") for i in answered]),
            "answer_relevancy": mean([i["metrics"].get("answer_relevancy") for i in answered]),
            "answer_correctness": mean([x.get("answer_correctness") for x in m]),
            "answer_token_f1": mean([x.get("answer_token_f1") for x in m]),
            "contextual_relevancy": mean([x.get("contextual_relevancy") for x in m]),
            "hallucination_rate": mean([1.0 if i["metrics"].get("hallucination") else 0.0 for i in answered]),
            "abstention_accuracy": mean([x.get("abstention_correct") for x in m]),
        },
        "operational": {
            "queries": len(items),
            "avg_retrieval_latency_ms": mean([x.get("retrieval_latency_ms") for x in m]),
            "avg_llm_latency_ms": mean([x.get("llm_latency_ms") for x in m]),
            "avg_total_latency_ms": mean([x.get("total_latency_ms") for x in m]),
            "avg_tokens_per_query": mean([x.get("total_tokens") for x in m]),
            "avg_cost_per_query_usd": mean([x.get("cost_usd") for x in m]),
            "verification_failure_rate": mean([1.0 if x.get("verification_failed") else 0.0 for x in m]),
            "abstention_rate": mean([1.0 if x.get("abstained") else 0.0 for x in m]),
        },
    }
