"""Query transformation: conversational resolution, rewriting, expansion, multi-query."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.config import get_settings
from app.generation.llm_base import LLMMessage, LLMProvider
from app.generation.prompts import QUERY_REWRITE_SYSTEM, format_history
from app.utils.errors import ProviderError
from app.utils.logging import get_logger

log = get_logger(__name__)


class QueryPlan(BaseModel):
    standalone_question: str
    search_queries: list[str] = Field(default_factory=list)
    is_ambiguous: bool = False


class QueryRewriter:
    def __init__(self, llm: LLMProvider) -> None:
        self.llm = llm
        self.settings = get_settings()

    async def rewrite(
        self,
        question: str,
        history: list[dict[str, str]] | None = None,
        *,
        broaden: bool = False,
    ) -> QueryPlan:
        n = self.settings.multi_query_count + (2 if broaden else 0)
        user = (
            f"<history>\n{format_history(history or [])}\n</history>\n\n"
            f"<latest_question>\n{question}\n</latest_question>"
        )
        if broaden:
            user += (
                "\n\nThe previous searches found little relevant material. Produce broader, "
                "alternative phrasings and related terminology."
            )
        try:
            plan = await self.llm.complete_structured(
                QUERY_REWRITE_SYSTEM.format(n=n),
                [LLMMessage("user", user)],
                QueryPlan,
                max_tokens=2000,
                purpose="query_rewrite",
            )
        except ProviderError as exc:
            # Degrade gracefully: retrieval still runs on the original question.
            log.warning("query_rewrite_failed", error=str(exc))
            return QueryPlan(standalone_question=question, search_queries=[question])
        queries = [plan.standalone_question, question, *plan.search_queries]
        plan.search_queries = list(dict.fromkeys(q.strip() for q in queries if q and q.strip()))[: n + 2]
        return plan
