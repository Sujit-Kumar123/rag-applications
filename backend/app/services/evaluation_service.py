"""Evaluation runs: execute a dataset through the full pipeline and compute metrics."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.evaluation import metrics as M
from app.ingestion.embeddings.providers import get_embedding_provider
from app.models import EvaluationDataset, EvaluationRun, VerificationResult
from app.schemas.rag import ClaimStatus, RetrievedChunk
from app.services import container
from app.services.rag_service import RAGService
from app.utils.errors import AppError, NotFoundError, ValidationError
from app.utils.logging import get_logger
from app.verification.claim_extractor import ExtractedClaim
from app.verification.evidence_matcher import EvidenceCandidate
from app.verification.hallucination_detector import HallucinationDetector

log = get_logger(__name__)

SUPPORTED_FRAMEWORKS = {"native", "ragas", "deepeval"}
DETECTOR_BENCHMARK = Path(__file__).resolve().parents[2] / "evaluation_data" / "detector_benchmark.json"


class EvaluationService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = get_settings()

    async def create_run(
        self, workspace_id: uuid.UUID, dataset_id: uuid.UUID, frameworks: list[str], user_id: uuid.UUID | None
    ) -> EvaluationRun:
        unknown = set(frameworks) - SUPPORTED_FRAMEWORKS
        if unknown:
            raise ValidationError(f"Unknown evaluation frameworks: {sorted(unknown)}")
        dataset = await self.session.scalar(
            select(EvaluationDataset).where(
                EvaluationDataset.id == dataset_id, EvaluationDataset.workspace_id == workspace_id
            )
        )
        if dataset is None:
            raise NotFoundError("Dataset not found")
        run = EvaluationRun(
            workspace_id=workspace_id,
            dataset_id=dataset_id,
            triggered_by=user_id,
            status="pending",
            frameworks=list(dict.fromkeys(["native", *frameworks])),
            config={
                "llm": f"{self.settings.llm_provider}:{self.settings.llm_model}",
                "verifier": f"{self.settings.effective_verifier_provider}:{self.settings.effective_verifier_model}",
                "embedding_model": self.settings.embedding_model,
                "reranker": f"{self.settings.reranker_provider}:{self.settings.reranker_model}",
                "chunk_strategy": str(self.settings.chunk_strategy),
                "thresholds": {
                    "min_relevance_score": self.settings.min_relevance_score,
                    "strong_relevance_score": self.settings.strong_relevance_score,
                    "high_confidence_faithfulness": self.settings.high_confidence_faithfulness,
                    "low_confidence_faithfulness": self.settings.low_confidence_faithfulness,
                },
            },
        )
        self.session.add(run)
        await self.session.commit()
        await self.session.refresh(run)
        return run

    async def execute_run(self, run_id: uuid.UUID) -> EvaluationRun:
        run = await self.session.get(EvaluationRun, run_id)
        if run is None:
            raise NotFoundError("Evaluation run not found")
        dataset = await self.session.get(EvaluationDataset, run.dataset_id)
        run.status = "running"
        run.started_at = datetime.now(UTC)
        await self.session.commit()
        try:
            results = await self._evaluate_items(run.workspace_id, dataset.items if dataset else [])
            metrics: dict[str, Any] = M.aggregate(results)
            samples = [
                {
                    "question": r["question"],
                    "answer": r["answer"],
                    "contexts": r["retrieved_context"],
                    "ground_truth": r.get("ground_truth"),
                }
                for r in results
                if not r["metrics"].get("abstained")
            ]
            metrics["frameworks"] = {}
            for fw in run.frameworks:
                if fw == "native" or not samples:
                    continue
                try:
                    if fw == "ragas":
                        from app.evaluation.ragas_evaluator import evaluate_with_ragas

                        fw_result = await evaluate_with_ragas(samples)
                    else:
                        from app.evaluation.deepeval_evaluator import evaluate_with_deepeval

                        fw_result = await evaluate_with_deepeval(samples)
                    metrics["frameworks"][fw] = fw_result["summary"]
                except AppError as exc:
                    metrics["frameworks"][fw] = {"error": exc.detail}
                except Exception as exc:
                    log.exception("framework_evaluation_failed", framework=fw)
                    metrics["frameworks"][fw] = {"error": f"{type(exc).__name__}: {exc}"[:500]}
            run.results = results
            run.metrics = metrics
            run.status = "completed"
        except Exception as exc:
            log.exception("evaluation_failed", run_id=str(run_id))
            run.status = "failed"
            run.error_message = exc.detail if isinstance(exc, AppError) else f"{type(exc).__name__}: {exc}"
        run.completed_at = datetime.now(UTC)
        await self.session.commit()
        return run

    async def _evaluate_items(self, workspace_id: uuid.UUID, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        rag = RAGService(self.session)
        embedder = get_embedding_provider()
        judge = container.get_verifier_llm()
        out: list[dict[str, Any]] = []
        for item in items:
            question = item["question"]
            expected = item.get("expected_sources") or []
            ground_truth = item.get("ground_truth")
            try:
                result = await rag.run_pipeline(workspace_id, question, trace_metadata={"evaluation": True})
            except AppError as exc:
                out.append(self._failed_item(item, exc.detail))
                continue
            resp = result.response
            context: list[RetrievedChunk] = result.context
            ranked_sources = [c.filename for c in context]
            abstained = M.is_abstention(resp)
            m: dict[str, Any] = {
                "hit_rate": M.hit_rate(ranked_sources, expected),
                "reciprocal_rank": M.reciprocal_rank(ranked_sources, expected),
                "context_precision": M.context_precision(ranked_sources, expected),
                "context_recall": M.context_recall(ranked_sources, expected),
                "retrieval_relevance": M.mean([c.relevance for c in context]),
                "contextual_relevancy": M.contextual_relevancy(context, self.settings.min_relevance_score),
                "faithfulness": None if abstained else resp.faithfulness_score,
                "hallucination": M.has_hallucination(resp),
                "abstained": abstained,
                "abstention_correct": 1.0 if abstained == bool(item.get("expect_abstain")) else 0.0,
                "verification_failed": resp.needs_human_review or resp.verification_status.value == "rejected",
                "retrieval_latency_ms": resp.timings_ms.get("rag.retrieval"),
                "llm_latency_ms": resp.usage.get("llm_latency_ms"),
                "total_latency_ms": result.total_ms,
                "total_tokens": resp.usage.get("total_tokens"),
                "cost_usd": resp.usage.get("cost_usd"),
            }
            if not abstained:
                m["answer_relevancy"] = round(await M.answer_relevancy(embedder, question, resp.answer), 4)
            if ground_truth and not item.get("expect_abstain"):
                if abstained:
                    m["answer_correctness"], m["answer_token_f1"] = 0.0, 0.0
                else:
                    corr = await M.answer_correctness(judge, question, resp.answer, ground_truth)
                    m["answer_correctness"] = corr["llm_score"]
                    m["answer_token_f1"] = corr["token_f1"]
                    m["correctness_reasoning"] = corr["reasoning"]
            out.append(
                {
                    "question": question,
                    "ground_truth": ground_truth,
                    "expected_sources": expected,
                    "expect_abstain": bool(item.get("expect_abstain")),
                    "retrieved_sources": list(dict.fromkeys(ranked_sources)),
                    "retrieved_context": [c.text for c in context],
                    "answer": resp.answer,
                    "confidence": resp.confidence.value,
                    "verification_status": resp.verification_status.value,
                    "faithfulness_score": resp.faithfulness_score,
                    "verification": {
                        "claims": [
                            {"claim": c.claim, "status": c.status.value, "citation_valid": c.citation_valid}
                            for c in resp.claims
                        ],
                        "conflicts": len(resp.conflicts),
                        "needs_human_review": resp.needs_human_review,
                        "regenerations": resp.regenerations,
                    },
                    "metrics": m,
                    "latency_ms": result.total_ms,
                }
            )
        return out

    @staticmethod
    def _failed_item(item: dict[str, Any], error: str) -> dict[str, Any]:
        return {
            "question": item["question"],
            "ground_truth": item.get("ground_truth"),
            "expected_sources": item.get("expected_sources") or [],
            "retrieved_sources": [],
            "retrieved_context": [],
            "answer": "",
            "confidence": "none",
            "verification_status": "error",
            "faithfulness_score": 0.0,
            "error": error,
            "metrics": {"abstained": True, "verification_failed": True, "abstention_correct": 0.0},
            "latency_ms": 0,
        }

    async def operational_metrics(self, workspace_id: uuid.UUID) -> dict[str, Any]:
        """Live operational metrics from production traffic (verification results)."""
        rows = (
            await self.session.execute(
                select(VerificationResult.status, VerificationResult.needs_human_review, VerificationResult.details)
                .where(VerificationResult.workspace_id == workspace_id)
                .order_by(VerificationResult.created_at.desc())
                .limit(1000)
            )
        ).all()
        if not rows:
            return {"queries": 0}
        usage = [r.details.get("usage", {}) for r in rows if not r.details.get("cached")]
        return {
            "queries": len(rows),
            "abstention_rate": round(
                sum(1 for r in rows if r.status in ("insufficient_evidence", "rejected")) / len(rows), 4
            ),
            "verification_failure_rate": round(
                sum(1 for r in rows if r.needs_human_review or r.status == "rejected") / len(rows), 4
            ),
            "avg_tokens_per_query": M.mean([u.get("total_tokens") for u in usage]),
            "avg_cost_per_query_usd": M.mean([u.get("cost_usd") for u in usage]),
            "avg_llm_latency_ms": M.mean([u.get("llm_latency_ms") for u in usage]),
            "cache_hit_rate": round(sum(1 for r in rows if r.details.get("cached")) / len(rows), 4),
        }


async def run_detector_benchmark(path: Path | None = None) -> dict[str, Any]:
    """Independently evaluate the hallucination detector on labelled (claim, evidence) pairs.

    Reports accuracy and precision/recall for flagging unsupported/contradicted claims.
    """
    cases = json.loads((path or DETECTOR_BENCHMARK).read_text(encoding="utf-8"))
    detector = HallucinationDetector(container.get_verifier_llm())
    from app.schemas.rag import RetrievedChunk as RC

    claims, evidence = [], []
    for i, case in enumerate(cases):
        chunk = RC(
            chunk_id=uuid.uuid5(uuid.NAMESPACE_URL, f"bench-{i}"),
            document_id=uuid.uuid5(uuid.NAMESPACE_URL, f"bench-doc-{i}"),
            filename=case.get("source", "benchmark.txt"),
            content=case["evidence"],
            page_start=1,
        )
        claims.append(ExtractedClaim(text=case["claim"], cited_sources=["S1"]))
        evidence.append([EvidenceCandidate("S1", chunk, 1.0)])
    verdicts = await detector.verify(claims, evidence)
    tp = fp = fn = tn = correct = 0
    details = []
    for case, v in zip(cases, verdicts, strict=True):
        expected_bad = case["label"] in ("unsupported", "contradicted")
        predicted_bad = v.status in (ClaimStatus.UNSUPPORTED, ClaimStatus.CONTRADICTED)
        exact = v.status.value == case["label"] or (case["label"] == "supported" and v.status == ClaimStatus.SUPPORTED)
        correct += int(exact)
        tp += int(expected_bad and predicted_bad)
        fp += int(not expected_bad and predicted_bad)
        fn += int(expected_bad and not predicted_bad)
        tn += int(not expected_bad and not predicted_bad)
        details.append({"claim": case["claim"], "expected": case["label"], "predicted": v.status.value})
    n = len(cases)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    return {
        "cases": n,
        "label_accuracy": round(correct / n, 4) if n else None,
        "hallucination_flag_precision": round(precision, 4) if precision is not None else None,
        "hallucination_flag_recall": round(recall, 4) if recall is not None else None,
        "binary_accuracy": round((tp + tn) / n, 4) if n else None,
        "details": details,
    }
