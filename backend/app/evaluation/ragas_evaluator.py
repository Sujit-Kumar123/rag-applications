"""Ragas integration (optional dependency: ``pip install -r requirements-eval.txt``)."""

from __future__ import annotations

import asyncio
from typing import Any

from app.config import LLMProviderName, get_settings
from app.utils.errors import ProviderConfigurationError


def _langchain_llm() -> Any:
    s = get_settings()
    provider, model = s.effective_verifier_provider, s.effective_verifier_model
    try:
        if provider == LLMProviderName.ANTHROPIC:
            from langchain_anthropic import ChatAnthropic

            kwargs: dict[str, Any] = {"model": model, "max_tokens": 4096}
            if s.anthropic_api_key:
                kwargs["api_key"] = s.anthropic_api_key.get_secret_value()
            return ChatAnthropic(**kwargs)
        if provider in (LLMProviderName.OPENAI, LLMProviderName.OPENROUTER):
            from langchain_openai import ChatOpenAI

            key = s.openai_api_key if provider == LLMProviderName.OPENAI else s.openrouter_api_key
            return ChatOpenAI(
                model=model,
                api_key=key.get_secret_value() if key else None,
                base_url=s.openai_base_url if provider == LLMProviderName.OPENAI else s.openrouter_base_url,
            )
    except ImportError as exc:
        raise ProviderConfigurationError(
            f"Ragas with provider '{provider}' needs the matching langchain integration package: {exc}"
        ) from exc
    raise ProviderConfigurationError(f"Ragas adapter does not support verifier provider '{provider}'")


def _langchain_embeddings() -> Any:
    s = get_settings()
    try:
        from langchain_huggingface import HuggingFaceEmbeddings

        return HuggingFaceEmbeddings(model_name=s.embedding_model)
    except ImportError as exc:
        raise ProviderConfigurationError("Ragas needs langchain-huggingface for embeddings") from exc


def _evaluate_sync(samples: list[dict[str, Any]]) -> dict[str, Any]:
    try:
        from ragas import EvaluationDataset, evaluate
        from ragas.embeddings import LangchainEmbeddingsWrapper
        from ragas.llms import LangchainLLMWrapper
        from ragas.metrics import (
            Faithfulness,
            LLMContextPrecisionWithReference,
            LLMContextRecall,
            ResponseRelevancy,
        )
    except ImportError as exc:
        raise ProviderConfigurationError("ragas is not installed (pip install -r requirements-eval.txt)") from exc

    llm = LangchainLLMWrapper(_langchain_llm())
    emb = LangchainEmbeddingsWrapper(_langchain_embeddings())
    rows = [
        {
            "user_input": s["question"],
            "response": s["answer"],
            "retrieved_contexts": s["contexts"] or [""],
            "reference": s.get("ground_truth") or "",
        }
        for s in samples
    ]
    metrics: list[Any] = [Faithfulness(), ResponseRelevancy()]
    if all(r["reference"] for r in rows):
        metrics += [LLMContextPrecisionWithReference(), LLMContextRecall()]
    result = evaluate(EvaluationDataset.from_list(rows), metrics=metrics, llm=llm, embeddings=emb)
    df = result.to_pandas()
    summary = {col: round(float(df[col].mean()), 4) for col in df.columns if df[col].dtype.kind in "fi"}
    return {"summary": summary, "per_item": df.to_dict(orient="records")}


async def evaluate_with_ragas(samples: list[dict[str, Any]]) -> dict[str, Any]:
    return await asyncio.to_thread(_evaluate_sync, samples)
