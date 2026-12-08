"""BM25 keyword retrieval on PostgreSQL full-text search.

Candidates are fetched with the GIN-indexed ``tsvector`` (OR-semantics over
query lexemes), then scored with Okapi BM25 using workspace-level corpus
statistics (document frequency per lexeme, N, average document length).
Raw query tokens that look like identifiers/codes (``ISO-27001``, ``HR_204``)
get an exact-match bonus so technical terms are matched literally.
"""

from __future__ import annotations

import math
import re
import uuid

from sqlalchemy import Float, Integer, Text, bindparam, func, literal_column, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Document, DocumentChunk, DocumentStatus
from app.retrieval.base import Retriever, apply_scope, base_chunk_select, row_to_chunk
from app.schemas.rag import RetrievedChunk, SearchFilters

_TSV_ENTRY = re.compile(r"'((?:[^']|'')+)'(?::([\d,A-D]+))?")
_TECH_TOKEN = re.compile(r"\b[\w./-]*(?:\d[\w./-]*[A-Za-z]|[A-Za-z][\w./-]*\d|[A-Z]{2,}|\w+[-_]\w+)[\w./-]*\b")


def parse_tsvector(tsv: str) -> dict[str, int]:
    """'lexeme':1,4 'other':2  →  {lexeme: 2, other: 1}"""
    out: dict[str, int] = {}
    for lex, positions in _TSV_ENTRY.findall(tsv or ""):
        out[lex.replace("''", "'")] = len(positions.split(",")) if positions else 1
    return out


def _quote_lexeme(lexeme: str) -> str:
    return "'" + lexeme.replace("'", "''").replace("\\", "\\\\") + "'"


class KeywordSearch(Retriever):
    candidate_multiplier = 5

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.settings = get_settings()

    async def _query_lexemes(self, query: str) -> list[str]:
        rows = await self.session.execute(
            text("SELECT DISTINCT lexeme FROM unnest(to_tsvector(CAST(:lang AS regconfig), :q))"),
            {"lang": self.settings.fts_language, "q": query},
        )
        return [r[0] for r in rows if r[0]]

    async def search(
        self,
        workspace_id: uuid.UUID,
        query: str,
        top_k: int,
        filters: SearchFilters | None = None,
    ) -> list[RetrievedChunk]:
        lexemes = (await self._query_lexemes(query))[:32]
        if not lexemes:
            return []
        lang = self.settings.fts_language
        tsquery_str = " | ".join(_quote_lexeme(lx) for lx in lexemes)
        tsquery = func.to_tsquery(literal_column(f"'{lang}'::regconfig"), bindparam("tsq", tsquery_str))

        # 1) Corpus statistics for this workspace (single aggregate query).
        stat_cols = [
            func.count().label("n"),
            func.coalesce(func.avg(func.length(DocumentChunk.tsv)), 1).cast(Float).label("avgdl"),
        ]
        for i, lx in enumerate(lexemes):
            lx_query = func.to_tsquery(literal_column(f"'{lang}'::regconfig"), bindparam(f"lx{i}", _quote_lexeme(lx)))
            stat_cols.append(func.count().filter(DocumentChunk.tsv.op("@@")(lx_query)).cast(Integer).label(f"df{i}"))
        stats_stmt = (
            select(*stat_cols)
            .select_from(DocumentChunk)
            .join(Document, Document.id == DocumentChunk.document_id)
            .where(
                DocumentChunk.workspace_id == workspace_id,
                Document.status == DocumentStatus.INDEXED,
            )
        )
        stats = (await self.session.execute(stats_stmt)).one()
        n_docs = max(1, stats.n)
        avgdl = max(1.0, float(stats.avgdl or 1.0))
        df = {lx: getattr(stats, f"df{i}") or 0 for i, lx in enumerate(lexemes)}

        # 2) Candidate chunks via GIN index.
        stmt = base_chunk_select(
            DocumentChunk.tsv.cast(Text).label("tsv_text"),
            func.length(DocumentChunk.tsv).label("doclen"),
        )
        stmt = apply_scope(stmt, workspace_id, filters)
        stmt = (
            stmt.where(DocumentChunk.tsv.op("@@")(tsquery))
            .order_by(func.ts_rank_cd(DocumentChunk.tsv, tsquery).desc())
            .limit(max(top_k * self.candidate_multiplier, 50))
        )
        rows = (await self.session.execute(stmt, {"tsq": tsquery_str})).all()
        if not rows:
            return []

        # 3) Okapi BM25 scoring.
        k1, b = self.settings.bm25_k1, self.settings.bm25_b
        tech_tokens = {t.lower() for t in _TECH_TOKEN.findall(query) if len(t) >= 3}
        scored: list[tuple[float, object]] = []
        for row in rows:
            tf = parse_tsvector(row.tsv_text)
            dl = max(1, row.doclen or 1)
            score = 0.0
            for lx in lexemes:
                f = tf.get(lx, 0)
                if not f:
                    continue
                idf = math.log(1 + (n_docs - df[lx] + 0.5) / (df[lx] + 0.5))
                score += idf * (f * (k1 + 1)) / (f + k1 * (1 - b + b * dl / avgdl))
            if tech_tokens:
                lowered = row.content.lower()
                score += sum(1.5 for t in tech_tokens if t in lowered)
            scored.append((score, row))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [row_to_chunk(r, keyword_score=round(s, 6)) for s, r in scored[:top_k]]
