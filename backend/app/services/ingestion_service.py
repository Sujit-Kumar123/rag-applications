"""Document ingestion pipeline: parse → clean → chunk → dedupe → embed → store.

Idempotent: re-running for an already-indexed document version is a no-op
unless ``force`` is set (re-index), and a re-index atomically replaces the
previous chunks/embeddings with a new ``document_versions`` row.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import ChunkingStrategy, get_settings
from app.ingestion.chunking.strategies import build_chunker, drop_tiny_chunks
from app.ingestion.cleaning import clean_document
from app.ingestion.embeddings.providers import EmbeddingProvider, get_embedding_provider
from app.ingestion.loaders.storage import FileStorage, get_storage
from app.ingestion.parsers import get_parser
from app.models import Document, DocumentChunk, DocumentStatus, DocumentVersion, Embedding, Workspace
from app.utils.errors import AppError, DocumentProcessingError
from app.utils.logging import get_logger
from app.utils.metrics import INGESTION_DOCS
from app.utils.text import estimate_tokens, normalize_for_match, sha256_text

log = get_logger(__name__)


class IngestionService:
    def __init__(
        self,
        session: AsyncSession,
        embedder: EmbeddingProvider | None = None,
        storage: FileStorage | None = None,
    ) -> None:
        self.session = session
        self.settings = get_settings()
        self.embedder = embedder or get_embedding_provider()
        self.storage = storage or get_storage()

    async def ingest(
        self,
        document_id: uuid.UUID,
        *,
        force: bool = False,
        strategy: ChunkingStrategy | None = None,
    ) -> Document:
        doc = await self.session.get(Document, document_id)
        if doc is None:
            raise DocumentProcessingError(f"Document {document_id} not found")
        if doc.status == DocumentStatus.DELETING:
            log.info("ingest_skipped_deleting", document_id=str(document_id))
            return doc
        if doc.status == DocumentStatus.INDEXED and not force:
            log.info("ingest_skipped_already_indexed", document_id=str(document_id))
            return doc

        doc.status = DocumentStatus.PROCESSING
        doc.error_message = None
        await self.session.commit()

        try:
            await self._process(doc, strategy or self.settings.chunk_strategy)
            INGESTION_DOCS.labels(status="indexed").inc()
        except Exception as exc:
            await self.session.rollback()
            doc = await self.session.get(Document, document_id)
            if doc is not None:
                doc.status = DocumentStatus.FAILED
                doc.error_message = exc.detail if isinstance(exc, AppError) else f"{type(exc).__name__}: {exc}"
                await self.session.commit()
            INGESTION_DOCS.labels(status="failed").inc()
            log.exception("ingest_failed", document_id=str(document_id))
            raise
        return doc

    async def _process(self, doc: Document, strategy: ChunkingStrategy) -> None:
        path: Path = self.storage.path(doc.storage_path)
        if not path.exists():  # noqa: ASYNC240 - single stat call
            raise DocumentProcessingError("Original file is missing from storage")
        ext = path.suffix.lower()

        parser = get_parser(ext)
        parsed = await asyncio.to_thread(parser.parse, path)
        parsed = clean_document(parsed)
        if not parsed.blocks:
            raise DocumentProcessingError("No extractable text found (scanned document without OCR, or empty file)")

        chunker = build_chunker(strategy, embedder=self.embedder)
        chunks = drop_tiny_chunks(await chunker.chunk(parsed))

        # Remove duplicate chunks within the document.
        seen: set[str] = set()
        unique_chunks = []
        for c in chunks:
            h = sha256_text(normalize_for_match(c.content))
            if h in seen:
                continue
            seen.add(h)
            unique_chunks.append((h, c))
        if not unique_chunks:
            raise DocumentProcessingError("Document produced no chunks")

        vectors: list[list[float]] = []
        batch = self.settings.embedding_batch_size
        texts = [c.content for _, c in unique_chunks]
        for i in range(0, len(texts), batch):
            vectors.extend(await self.embedder.embed_documents(texts[i : i + batch]))

        # Atomic swap of the previous version's chunks for the new version.
        new_version = doc.current_version + 1
        version = DocumentVersion(
            document_id=doc.id,
            version_number=new_version,
            content_hash=doc.content_hash,
            chunking_strategy=str(strategy),
            chunk_size=self.settings.chunk_size,
            chunk_overlap=self.settings.chunk_overlap,
            embedding_model=self.embedder.model_name,
            ocr_pages=parsed.ocr_pages,
        )
        self.session.add(version)
        await self.session.flush()

        await self.session.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))

        base_meta = {"filename": doc.filename, **(doc.doc_metadata or {})}
        for idx, ((chash, c), vec) in enumerate(zip(unique_chunks, vectors, strict=True)):
            chunk = DocumentChunk(
                id=uuid.uuid4(),
                document_id=doc.id,
                version_id=version.id,
                workspace_id=doc.workspace_id,
                chunk_index=idx,
                content=c.content,
                content_hash=chash,
                page_start=c.page_start,
                page_end=c.page_end,
                section_title=(c.section_title or None) and c.section_title[:500],
                token_count=estimate_tokens(c.content),
                chunk_metadata={**base_meta, **c.metadata},
            )
            self.session.add(chunk)
            self.session.add(
                Embedding(
                    chunk_id=chunk.id,
                    workspace_id=doc.workspace_id,
                    model=self.embedder.model_name,
                    embedding=vec,
                )
            )

        doc.status = DocumentStatus.INDEXED
        doc.current_version = new_version
        doc.chunk_count = len(unique_chunks)
        doc.page_count = parsed.page_count
        doc.indexed_at = datetime.now(UTC)
        doc.doc_metadata = {**(doc.doc_metadata or {}), "parser": parsed.metadata, "ocr_pages": parsed.ocr_pages}
        await self.session.execute(
            update(Workspace)
            .where(Workspace.id == doc.workspace_id)
            .values(corpus_version=Workspace.corpus_version + 1)
        )
        await self.session.commit()
        log.info(
            "ingest_completed",
            document_id=str(doc.id),
            chunks=len(unique_chunks),
            pages=parsed.page_count,
            ocr_pages=parsed.ocr_pages,
            version=new_version,
        )


async def chunk_ids_for_document(session: AsyncSession, document_id: uuid.UUID) -> list[uuid.UUID]:
    rows = await session.scalars(select(DocumentChunk.id).where(DocumentChunk.document_id == document_id))
    return list(rows)
