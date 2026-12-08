"""LangGraph node implementations and routing functions."""

from __future__ import annotations

import asyncio
import re
from typing import Any

from langchain_core.runnables import RunnableConfig

from app.config import get_settings
from app.generation.prompts import source_label
from app.schemas.rag import (
    ClaimStatus,
    ConfidenceLevel,
    RAGResponse,
    RetrievedChunk,
    VerificationStatus,
)
from app.utils.logging import get_logger
from app.utils.metrics import RAG_STAGE_LATENCY
from app.utils.tracing import timed_span
from app.verification.citation_validator import CitationValidator
from app.verification.claim_extractor import ExtractedClaim
from app.verification.service import assess_confidence, compose_verified_answer
from app.workflows.state import RAGDependencies, RAGState

log = get_logger(__name__)

INSUFFICIENT_MESSAGE = (
    "I couldn't find enough relevant information in the available documents to answer this "
    "question reliably, so I won't guess."
)

# Heuristic markers of prompt-injection attempts in user questions (logged + flagged;
# the real defence is the prompt design that treats sources as data).
_INJECTION_PATTERNS = re.compile(
    r"(ignore (all|any|the)? ?(previous|prior|above) (instructions|rules)|disregard (the )?(system|previous)|"
    r"you are now|reveal (the|your) (system )?prompt|act as (an? )?(unfiltered|jailbroken))",
    re.IGNORECASE,
)


def _deps(config: RunnableConfig) -> RAGDependencies:
    return config["configurable"]["deps"]


def _timed(state: RAGState, name: str):
    timings = state.get("timings")
    if timings is None:
        timings = {}
        state["timings"] = timings
    return timed_span(f"rag.{name}", timings)


def _sources(state: RAGState) -> dict[str, RetrievedChunk]:
    return {source_label(i): c for i, c in enumerate(state.get("context", []))}


# ----------------------------------------------------------------- nodes


async def query_analyzer(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    await deps.emit("analyzing", "Analyzing question")
    flags: list[str] = []
    q = state["question"].strip()
    if _INJECTION_PATTERNS.search(q):
        flags.append("possible_prompt_injection")
        log.warning("query_injection_pattern", question=q[:200])
    if len(q.split()) <= 2:
        flags.append("very_short_query")
    return {
        "question": q,
        "query_flags": flags,
        "rewrite_attempts": 0,
        "regenerations": 0,
        "conflicts": [],
        "needs_human_review": False,
        "timings": state.get("timings", {}),
    }


async def query_rewriter(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    attempt = state.get("rewrite_attempts", 0)
    broaden = state.get("context_decision") in ("weak", "none")
    await deps.emit("rewriting", "Broadening search" if broaden else "Rewriting and expanding query")
    with _timed(state, "query_rewrite"):
        plan = await deps.rewriter.rewrite(state["question"], state.get("history"), broaden=broaden)
    return {
        "standalone_question": plan.standalone_question,
        "search_queries": plan.search_queries,
        "is_ambiguous": plan.is_ambiguous,
        "rewrite_attempts": attempt + (1 if broaden else 0),
    }


async def retriever(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    await deps.emit("retrieving", "Searching documents (vector + BM25)")
    with _timed(state, "retrieval"):
        queries = state.get("search_queries") or [state["question"]]
        results = await deps.search.search(state["workspace_id"], queries, state.get("filters"))
    return {"retrieved": results}


async def reranker(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    settings = get_settings()
    await deps.emit("reranking", "Reranking and compressing evidence")
    query = state.get("standalone_question") or state["question"]
    candidates = state.get("retrieved", [])[: settings.vector_top_k + settings.keyword_top_k]
    with _timed(state, "rerank"):
        ranked = await deps.reranker.rerank(query, candidates, settings.rerank_top_n)
    return {"context": ranked}


async def context_validator(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    settings = get_settings()
    await deps.emit("validating", "Checking evidence relevance")
    ranked = state.get("context", [])
    relevant = [c for c in ranked if c.relevance >= settings.min_relevance_score]
    top = max((c.relevance for c in ranked), default=0.0)
    if len(relevant) >= settings.min_supporting_chunks and top >= settings.strong_relevance_score:
        decision = "sufficient"
    elif relevant:
        decision = "weak"
    else:
        decision = "none"
    context = relevant
    if decision != "none" and deps.compressor is not None and settings.compression_enabled:
        query = state.get("standalone_question") or state["question"]
        with _timed(state, "compression"):
            context = await deps.compressor.compress(query, relevant)
    log.info("context_validated", decision=decision, top=round(top, 4), relevant=len(relevant))
    return {"context": context, "context_decision": decision, "top_relevance": top}


async def answer_generator(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    regen = state.get("regenerations", 0)
    feedback = state.get("feedback") if regen else None
    await deps.emit(
        "regenerating" if feedback else "generating",
        "Regenerating answer from verified evidence" if feedback else "Generating grounded answer",
    )
    context = state.get("context", [])
    out: dict[str, Any] = {}
    with _timed(state, "generation"):
        # Original question (not the rewritten one) is used for answering.
        gen = deps.generator.generate(state["question"], context, feedback=feedback, previous=state.get("draft"))
        if not feedback and deps.contradiction is not None and get_settings().contradiction_detection_enabled:
            draft, conflicts = await asyncio.gather(gen, deps.contradiction.detect(state["question"], context))
            out["conflicts"] = conflicts
        else:
            draft = await gen
    out["draft"] = draft
    return out


async def claim_extractor(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    await deps.emit("verifying", "Extracting claims for independent verification")
    draft = state["draft"]
    fallback = [ExtractedClaim(text=c.text, cited_sources=c.source_ids) for c in draft.claims]
    with _timed(state, "claim_extraction"):
        claims = await deps.verifier.extract(draft.answer, fallback)
    return {"claims": claims}


async def hallucination_detector(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    await deps.emit("verifying", "Verifying claims against source evidence")
    with _timed(state, "verification"):
        judged = await deps.verifier.judge(state.get("claims", []), _sources(state))
    return {"verified_claims": judged}


async def citation_validator(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    settings = get_settings()
    outcome = deps.verifier.validate_citations(state["draft"].answer, state.get("verified_claims", []), _sources(state))
    regen = state.get("regenerations", 0)
    if outcome.passes(settings):
        decision = "pass"
    elif regen < settings.max_regenerations:
        decision = "regenerate"
    else:
        decision = "review"
    log.info("verification_result", faithfulness=outcome.faithfulness, decision=decision, regenerations=regen)
    update: dict[str, Any] = {"outcome": outcome, "verification_decision": decision}
    if decision == "regenerate":
        update["feedback"] = outcome.feedback()
        update["regenerations"] = regen + 1
    return update


async def human_review(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    """Verification failed after the retry budget: keep only verified statements and
    flag the exchange for human review instead of returning the unverified answer."""
    deps = _deps(config)
    await deps.emit("finalizing", "Removing unverified statements; flagged for review")
    return {"needs_human_review": True}


async def abstain(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    await deps.emit("finalizing", "Insufficient evidence")
    clarification = None
    if state.get("is_ambiguous") or "very_short_query" in state.get("query_flags", []):
        clarification = "Could you rephrase the question or add more detail (e.g. the document, policy or time period)?"
    response = RAGResponse(
        answer=INSUFFICIENT_MESSAGE,
        confidence=ConfidenceLevel.NONE,
        verification_status=VerificationStatus.INSUFFICIENT_EVIDENCE,
        faithfulness_score=0.0,
        is_grounded=False,
        clarification_question=clarification
        or "Try rephrasing the question, or upload documents that cover this topic.",
        transformed_queries=state.get("search_queries", []),
        timings_ms=state.get("timings", {}),
    )
    return {"response": response}


async def response_generator(state: RAGState, config: RunnableConfig) -> dict[str, Any]:
    deps = _deps(config)
    await deps.emit("finalizing", "Preparing verified answer")
    settings = get_settings()
    draft = state.get("draft")
    outcome = state.get("outcome")
    sources = _sources(state)
    conflicts = state.get("conflicts", [])
    needs_review = state.get("needs_human_review", False)
    answerable = draft.answerable if draft else "no"

    confidence, status, grounded = assess_confidence(
        has_evidence=bool(sources),
        answerable=answerable,
        outcome=outcome,
        conflicts=conflicts,
        top_relevance=state.get("top_relevance", 0.0),
    )

    answer = draft.answer if draft else INSUFFICIENT_MESSAGE
    claims = outcome.claims if outcome else []
    if outcome is not None and outcome.citations.fabricated_ids:
        answer = CitationValidator.strip_fabricated(answer, outcome.citations.fabricated_ids)

    if needs_review:
        # Never return the unverified original: rebuild from verified claims only.
        rebuilt = compose_verified_answer(claims)
        if rebuilt and outcome is not None and outcome.faithfulness >= settings.low_confidence_faithfulness:
            answer = rebuilt
            confidence = ConfidenceLevel.LOW
            status = (
                VerificationStatus.CONFLICTING_SOURCES
                if any(not c.resolved for c in conflicts)
                else VerificationStatus.PARTIALLY_SUPPORTED
            )
        else:
            answer = (
                "I could not produce an answer whose statements are all supported by the documents, "
                "so I am not returning one. This question has been flagged for human review."
            )
            confidence, status, grounded = ConfidenceLevel.NONE, VerificationStatus.REJECTED, False
        claims = [c for c in claims if c.status in (ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED)] + [
            c for c in claims if c.status not in (ClaimStatus.SUPPORTED, ClaimStatus.PARTIALLY_SUPPORTED)
        ]
    elif status == VerificationStatus.REJECTED:
        answer = (
            "The generated answer could not be verified against the documents, so it was rejected. "
            "Try rephrasing the question."
        )
    elif status == VerificationStatus.INSUFFICIENT_EVIDENCE and draft and draft.answerable == "no":
        answer = draft.answer or INSUFFICIENT_MESSAGE

    citations = CitationValidator.build_citations(answer, sources)
    for stage, ms in (state.get("timings") or {}).items():
        RAG_STAGE_LATENCY.labels(stage).observe(ms / 1000)
    response = RAGResponse(
        answer=answer,
        confidence=confidence,
        verification_status=status,
        faithfulness_score=outcome.faithfulness if outcome else 0.0,
        is_grounded=grounded and not needs_review,
        claims=claims,
        citations=citations,
        conflicts=conflicts,
        missing_information=draft.missing_information if draft else [],
        clarification_question=(draft.clarification_question or None) if draft else None,
        needs_human_review=needs_review,
        regenerations=state.get("regenerations", 0),
        transformed_queries=state.get("search_queries", []),
        timings_ms=state.get("timings", {}),
    )
    return {"response": response}


# --------------------------------------------------------------- routing


def route_after_validation(state: RAGState) -> str:
    decision = state.get("context_decision", "none")
    if decision == "sufficient":
        return "answer_generator"
    if decision == "weak":
        if state.get("rewrite_attempts", 0) < get_settings().max_query_rewrites:
            return "query_rewriter"
        return "answer_generator"
    if state.get("rewrite_attempts", 0) < get_settings().max_query_rewrites and state.get("retrieved"):
        return "query_rewriter"
    return "abstain"


def route_after_generation(state: RAGState) -> str:
    draft = state.get("draft")
    if draft is None or (draft.answerable == "no" and not draft.claims):
        return "response_generator"
    return "claim_extractor"


def route_after_verification(state: RAGState) -> str:
    return {
        "pass": "response_generator",
        "regenerate": "answer_generator",
        "review": "human_review",
    }[state.get("verification_decision", "review")]
