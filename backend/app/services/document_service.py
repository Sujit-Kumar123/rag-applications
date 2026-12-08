"""Document management: upload (idempotent), list, get, delete, re-index."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.ingestion.loaders.storage import FileStorage, get_storage
from app.ingestion.loaders.validation import validate_upload
from app.models import Document, DocumentChunk, DocumentStatus, Workspace
from app.utils.errors import ConflictError, NotFoundError
from app.utils.logging import get_logger
from app.utils.text import sha256_bytes

log = get_logger(__name__)


class DocumentService:
    def __init__(self, session: AsyncSession, storage: FileStorage | None = None) -> None:
        self.session = session
        self.storage = storage or get_storage()

    async def create_from_upload(
        self,
        *,
        workspace_id: uuid.UUID,
        user_id: uuid.UUID,
        filename: str | None,
        data: bytes,
        priority: int = 0,
        version_label: str | None = None,
    ) -> tuple[Document, bool]:
        """Returns (document, duplicate). Identical content in the same workspace is not re-ingested."""
        upload = validate_upload(filename, data)
        content_hash = sha256_bytes(data)
        existing = await self.session.scalar(
            select(Document).where(Document.workspace_id == workspace_id, Document.content_hash == content_hash)
        )
        if existing is not None and existing.status != DocumentStatus.DELETING:
            return existing, True

        doc_id = uuid.uuid4()
        key = self.storage.save(workspace_id, doc_id, upload.extension, data)
        doc = Document(
            id=doc_id,
            workspace_id=workspace_id,
            uploaded_by=user_id,
            filename=upload.filename,
            mime_type=upload.mime_type,
            file_size=upload.size,
            content_hash=content_hash,
            storage_path=key,
            status=DocumentStatus.PENDING,
            priority=priority,
            version_label=version_label,
            doc_metadata={},
        )
        self.session.add(doc)
        try:
            await self.session.flush()
        except IntegrityError as exc:  # concurrent identical upload
            await self.session.rollback()
            self.storage.delete(key)
            existing = await self.session.scalar(
                select(Document).where(Document.workspace_id == workspace_id, Document.content_hash == content_hash)
            )
            if existing is None:
                raise ConflictError("Concurrent upload conflict; retry") from exc
            return existing, True
        return doc, False

    async def list(
        self, workspace_id: uuid.UUID, *, offset: int, limit: int, status: str | None = None
    ) -> tuple[list[Document], int]:
        base = select(Document).where(Document.workspace_id == workspace_id)
        if status:
            base = base.where(Document.status == status)
        total = await self.session.scalar(select(func.count()).select_from(base.subquery()))
        rows = await self.session.scalars(base.order_by(Document.created_at.desc()).offset(offset).limit(limit))
        return list(rows), int(total or 0)

    async def get(self, workspace_id: uuid.UUID, document_id: uuid.UUID) -> Document:
        # Ownership check is part of the query: a document from another workspace is "not found".
        doc = await self.session.scalar(
            select(Document).where(Document.id == document_id, Document.workspace_id == workspace_id)
        )
        if doc is None:
            raise NotFoundError("Document not found")
        return doc

    async def get_chunk(self, workspace_id: uuid.UUID, document_id: uuid.UUID, chunk_id: uuid.UUID) -> DocumentChunk:
        chunk = await self.session.scalar(
            select(DocumentChunk).where(
                DocumentChunk.id == chunk_id,
                DocumentChunk.document_id == document_id,
                DocumentChunk.workspace_id == workspace_id,
            )
        )
        if chunk is None:
            raise NotFoundError("Chunk not found")
        return chunk

    async def chunk_preview(self, document_id: uuid.UUID, limit: int = 20) -> list[DocumentChunk]:
        rows = await self.session.scalars(
            select(DocumentChunk)
            .where(DocumentChunk.document_id == document_id)
            .order_by(DocumentChunk.chunk_index)
            .limit(limit)
        )
        return list(rows)

    async def delete(self, workspace_id: uuid.UUID, document_id: uuid.UUID) -> None:
        """Secure delete: DB rows (chunks/embeddings cascade) + overwritten original file."""
        doc = await self.get(workspace_id, document_id)
        key = doc.storage_path
        await self.session.delete(doc)
        await self.session.execute(
            update(Workspace).where(Workspace.id == workspace_id).values(corpus_version=Workspace.corpus_version + 1)
        )
        await self.session.flush()
        try:
            self.storage.delete(key)
        except OSError as exc:
            log.error("secure_delete_failed", document_id=str(document_id), error=str(exc))

    async def mark_for_reindex(self, workspace_id: uuid.UUID, document_id: uuid.UUID) -> Document:
        doc = await self.get(workspace_id, document_id)
        if doc.status == DocumentStatus.PROCESSING:
            raise ConflictError("Document is currently being processed")
        doc.status = DocumentStatus.PENDING
        doc.error_message = None
        await self.session.flush()
        return doc
