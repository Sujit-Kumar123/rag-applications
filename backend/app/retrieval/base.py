"""Retriever / reranker interfaces and shared query helpers."""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from typing import Any

from sqlalchemy import Select, select

from app.models import Document, DocumentChunk, DocumentStatus
from app.schemas.rag import RetrievedChunk, SearchFilters


class Retriever(ABC):
    @abstractmethod
    async def search(
        self,
        workspace_id: uuid.UUID,
        query: str,
        top_k: int,
        filters: SearchFilters | None = None,
    ) -> list[RetrievedChunk]: ...


class Reranker(ABC):
    @abstractmethod
    async def rerank(self, query: str, chunks: list[RetrievedChunk], top_n: int) -> list[RetrievedChunk]: ...


def base_chunk_select(*extra: Any) -> Select[Any]:
    return select(
        DocumentChunk.id,
        DocumentChunk.document_id,
        DocumentChunk.content,
        DocumentChunk.page_start,
        DocumentChunk.page_end,
        DocumentChunk.section_title,
        DocumentChunk.chunk_index,
        DocumentChunk.chunk_metadata,
        Document.filename,
        Document.priority,
        Document.version_label,
        *extra,
    ).join(Document, Document.id == DocumentChunk.document_id)


def apply_scope(stmt: Select[Any], workspace_id: uuid.UUID, filters: SearchFilters | None) -> Select[Any]:
    """Workspace isolation + metadata filtering. Every retrieval query goes through here."""
    stmt = stmt.where(
        DocumentChunk.workspace_id == workspace_id,
        Document.workspace_id == workspace_id,
        Document.status == DocumentStatus.INDEXED,
    )
    if filters:
        if filters.document_ids:
            stmt = stmt.where(DocumentChunk.document_id.in_(filters.document_ids))
        if filters.filenames:
            stmt = stmt.where(Document.filename.in_(filters.filenames))
        if filters.metadata:
            stmt = stmt.where(DocumentChunk.chunk_metadata.contains(filters.metadata))
    return stmt


def row_to_chunk(row: Any, **scores: float | None) -> RetrievedChunk:
    return RetrievedChunk(
        chunk_id=row.id,
        document_id=row.document_id,
        filename=row.filename,
        content=row.content,
        page_start=row.page_start,
        page_end=row.page_end,
        section_title=row.section_title,
        chunk_index=row.chunk_index,
        metadata=row.chunk_metadata or {},
        document_priority=row.priority or 0,
        document_version=row.version_label,
        **scores,
    )
