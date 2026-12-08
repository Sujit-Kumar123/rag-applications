"""LangGraph orchestration of the grounded RAG pipeline.

query_analyzer → query_rewriter → retriever → reranker → context_validator
    context_validator ─ sufficient ─────────────▶ answer_generator
                      ─ weak (rewrites left) ───▶ query_rewriter (broaden)
                      ─ none (rewrites left) ───▶ query_rewriter (broaden)
                      ─ none (exhausted) ───────▶ abstain → END
answer_generator ─ unanswerable ─▶ response_generator
                 ─ otherwise ────▶ claim_extractor → hallucination_detector → citation_validator
citation_validator ─ pass ───────────────▶ response_generator → END
                   ─ fail (retries left) ▶ answer_generator (with verifier feedback)
                   ─ fail (exhausted) ───▶ human_review → response_generator → END
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from langgraph.graph import END, START, StateGraph

from app.workflows import nodes
from app.workflows.state import RAGState


@lru_cache
def build_rag_graph() -> Any:
    g = StateGraph(RAGState)
    g.add_node("query_analyzer", nodes.query_analyzer)
    g.add_node("query_rewriter", nodes.query_rewriter)
    g.add_node("retriever", nodes.retriever)
    g.add_node("reranker", nodes.reranker)
    g.add_node("context_validator", nodes.context_validator)
    g.add_node("answer_generator", nodes.answer_generator)
    g.add_node("claim_extractor", nodes.claim_extractor)
    g.add_node("hallucination_detector", nodes.hallucination_detector)
    g.add_node("citation_validator", nodes.citation_validator)
    g.add_node("human_review", nodes.human_review)
    g.add_node("response_generator", nodes.response_generator)
    g.add_node("abstain", nodes.abstain)

    g.add_edge(START, "query_analyzer")
    g.add_edge("query_analyzer", "query_rewriter")
    g.add_edge("query_rewriter", "retriever")
    g.add_edge("retriever", "reranker")
    g.add_edge("reranker", "context_validator")
    g.add_conditional_edges(
        "context_validator",
        nodes.route_after_validation,
        {"answer_generator": "answer_generator", "query_rewriter": "query_rewriter", "abstain": "abstain"},
    )
    g.add_conditional_edges(
        "answer_generator",
        nodes.route_after_generation,
        {"claim_extractor": "claim_extractor", "response_generator": "response_generator"},
    )
    g.add_edge("claim_extractor", "hallucination_detector")
    g.add_edge("hallucination_detector", "citation_validator")
    g.add_conditional_edges(
        "citation_validator",
        nodes.route_after_verification,
        {
            "response_generator": "response_generator",
            "answer_generator": "answer_generator",
            "human_review": "human_review",
        },
    )
    g.add_edge("human_review", "response_generator")
    g.add_edge("response_generator", END)
    g.add_edge("abstain", END)
    return g.compile()


def mermaid_diagram() -> str:
    return build_rag_graph().get_graph().draw_mermaid()
