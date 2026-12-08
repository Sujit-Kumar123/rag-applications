from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, File, Form, Query, Request, UploadFile, status
from fastapi.responses import FileResponse

from app.auth.dependencies import DbSession, WorkspaceEditor, WorkspaceViewer
from app.config import get_settings
from app.ingestion.loaders.storage import get_storage
from app.schemas.api import (
    ChunkOut,
    DocumentDetail,
    DocumentOut,
    DocumentUploadResponse,
    ReindexResponse,
)
from app.schemas.common import Page
from app.services.audit import record_audit
from app.services.document_service import DocumentService
from app.tasks.dispatch import dispatch_ingestion
from app.utils.errors import NotFoundError, PayloadTooLargeError
from app.utils.rate_limit import check_rate_limit, client_ip

router = APIRouter(prefix="/documents", tags=["documents"])


async def _read_limited(file: UploadFile, limit: int) -> bytes:
    """Read at most ``limit`` bytes; reject larger uploads without buffering them."""
    data = bytearray()
    while chunk := await file.read(1024 * 1024):
        data.extend(chunk)
        if len(data) > limit:
            raise PayloadTooLargeError(f"File exceeds {limit // (1024 * 1024)} MB limit")
    return bytes(data)


@router.post("/upload", response_model=DocumentUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(
    ctx: WorkspaceEditor,
    session: DbSession,
    request: Request,
    background: BackgroundTasks,
    file: Annotated[UploadFile, File(description="PDF, DOCX, TXT, CSV or Markdown")],
    priority: Annotated[int, Form(ge=0, le=100)] = 0,
    version_label: Annotated[str | None, Form(max_length=64)] = None,
) -> DocumentUploadResponse:
    await check_rate_limit(f"upload:{ctx.user.id}", 30, 60)
    data = await _read_limited(file, get_settings().max_upload_bytes)
    service = DocumentService(session)
    doc, duplicate = await service.create_from_upload(
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        filename=file.filename,
        data=data,
        priority=priority,
        version_label=version_label,
    )
    if not duplicate:
        record_audit(
            session,
            "document.upload",
            user_id=ctx.user.id,
            workspace_id=ctx.workspace_id,
            resource_type="document",
            resource_id=doc.id,
            ip_address=client_ip(request),
            details={"filename": doc.filename, "size": doc.file_size},
        )
    await session.commit()
    await session.refresh(doc)
    task_id = None if duplicate else dispatch_ingestion(doc.id, background)
    return DocumentUploadResponse(document=DocumentOut.model_validate(doc), duplicate=duplicate, task_id=task_id)


@router.get("/", response_model=Page[DocumentOut])
async def list_documents(
    ctx: WorkspaceViewer,
    session: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
    status_filter: Annotated[str | None, Query(alias="status", pattern="^(pending|processing|indexed|failed)$")] = None,
) -> Page[DocumentOut]:
    docs, total = await DocumentService(session).list(
        ctx.workspace_id, offset=(page - 1) * page_size, limit=page_size, status=status_filter
    )
    return Page(items=[DocumentOut.model_validate(d) for d in docs], total=total, page=page, page_size=page_size)


@router.get("/{document_id}", response_model=DocumentDetail)
async def get_document(document_id: uuid.UUID, ctx: WorkspaceViewer, session: DbSession) -> DocumentDetail:
    service = DocumentService(session)
    doc = await service.get(ctx.workspace_id, document_id)
    chunks = await service.chunk_preview(doc.id)
    detail = DocumentDetail.model_validate(doc)
    detail.chunks_preview = [ChunkOut.model_validate(c) for c in chunks]
    return detail


@router.get("/{document_id}/chunks/{chunk_id}", response_model=ChunkOut)
async def get_chunk(document_id: uuid.UUID, chunk_id: uuid.UUID, ctx: WorkspaceViewer, session: DbSession) -> ChunkOut:
    chunk = await DocumentService(session).get_chunk(ctx.workspace_id, document_id, chunk_id)
    return ChunkOut.model_validate(chunk)


@router.get("/{document_id}/file", response_class=FileResponse)
async def download_original(document_id: uuid.UUID, ctx: WorkspaceViewer, session: DbSession) -> FileResponse:
    doc = await DocumentService(session).get(ctx.workspace_id, document_id)
    path = get_storage().path(doc.storage_path)
    if not path.exists():
        raise NotFoundError("Original file not available")
    return FileResponse(
        path,
        media_type=doc.mime_type,
        filename=doc.filename,
        content_disposition_type="inline",
        headers={"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"},
    )


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(document_id: uuid.UUID, ctx: WorkspaceEditor, session: DbSession, request: Request) -> None:
    await DocumentService(session).delete(ctx.workspace_id, document_id)
    record_audit(
        session,
        "document.delete",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace_id,
        resource_type="document",
        resource_id=document_id,
        ip_address=client_ip(request),
    )
    await session.commit()


@router.post("/{document_id}/reindex", response_model=ReindexResponse, status_code=status.HTTP_202_ACCEPTED)
async def reindex_document(
    document_id: uuid.UUID, ctx: WorkspaceEditor, session: DbSession, background: BackgroundTasks
) -> ReindexResponse:
    doc = await DocumentService(session).mark_for_reindex(ctx.workspace_id, document_id)
    record_audit(
        session,
        "document.reindex",
        user_id=ctx.user.id,
        workspace_id=ctx.workspace_id,
        resource_type="document",
        resource_id=document_id,
    )
    await session.commit()
    task_id = dispatch_ingestion(doc.id, background, force=True)
    return ReindexResponse(document_id=doc.id, status=doc.status, task_id=task_id)
