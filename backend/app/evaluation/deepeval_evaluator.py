"""DeepEval integration (optional dependency). Uses the configured verifier LLM as judge."""

from __future__ import annotations

import asyncio
from typing import Any

from app.generation.llm_base import LLMMessage
from app.generation.llm_factory import get_verifier_llm
from app.utils.errors import ProviderConfigurationError


def _judge_model() -> Any:
    from deepeval.models import DeepEvalBaseLLM

    llm = get_verifier_llm()

    class ProviderJudge(DeepEvalBaseLLM):
        """Adapts our provider abstraction to DeepEval's judge interface."""

        def __init__(self) -> None:
            self.llm = llm

        def load_model(self) -> Any:
            return self.llm

        async def a_generate(self, prompt: str, schema: Any = None) -> Any:
            if schema is not None:
                return await self.llm.complete_structured(
                    "You are an evaluation judge. Reply with JSON only.",
                    [LLMMessage("user", prompt)],
                    schema,
                    purpose="deepeval",
                )
            result = await self.llm.complete(
                "You are an evaluation judge.", [LLMMessage("user", prompt)], purpose="deepeval"
            )
            return result.text

        def generate(self, prompt: str, schema: Any = None) -> Any:
            return asyncio.run(self.a_generate(prompt, schema))

        def get_model_name(self) -> str:
            return f"{llm.name}:{llm.model}"

    return ProviderJudge()


async def evaluate_with_deepeval(samples: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        from deepeval.metrics import (
            AnswerRelevancyMetric,
            ContextualPrecisionMetric,
            ContextualRecallMetric,
            ContextualRelevancyMetric,
            FaithfulnessMetric,
            HallucinationMetric,
        )
        from deepeval.test_case import LLMTestCase
    except ImportError as exc:
        raise ProviderConfigurationError("deepeval is not installed (pip install -r requirements-eval.txt)") from exc

    judge = _judge_model()
    per_item: list[dict[str, Any]] = []
    totals: dict[str, list[float]] = {}
    for s in samples:
        contexts = s["contexts"] or [""]
        case = LLMTestCase(
            input=s["question"],
            actual_output=s["answer"],
            expected_output=s.get("ground_truth") or None,
            retrieval_context=contexts,
            context=contexts,
        )
        metrics: list[Any] = [
            FaithfulnessMetric(model=judge, async_mode=True),
            AnswerRelevancyMetric(model=judge, async_mode=True),
            ContextualRelevancyMetric(model=judge, async_mode=True),
            HallucinationMetric(model=judge, async_mode=True),
        ]
        if s.get("ground_truth"):
            metrics += [
                ContextualPrecisionMetric(model=judge, async_mode=True),
                ContextualRecallMetric(model=judge, async_mode=True),
            ]
        scores: dict[str, float | None] = {}
        for metric in metrics:
            name = type(metric).__name__.replace("Metric", "").lower()
            try:
                await metric.a_measure(case, _show_indicator=False)
                scores[name] = float(metric.score) if metric.score is not None else None
            except Exception as exc:  # one failing metric must not abort the run
                scores[name] = None
                scores[f"{name}_error"] = str(exc)[:200]  # type: ignore[assignment]
            if isinstance(scores.get(name), float):
                totals.setdefault(name, []).append(scores[name])  # type: ignore[arg-type]
        per_item.append({"question": s["question"], **scores})
    summary = {k: round(sum(v) / len(v), 4) for k, v in totals.items() if v}
    return {"summary": summary, "per_item": per_item}
