from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import selectinload

from app.auth.dependencies import DbSession, WorkspaceViewer, rate_limit_chat
from app.database import get_sessionmaker
from app.models import Conversation, Message, UserFeedback
from app.schemas.api import (
    ChatQueryRequest,
    ConversationDetail,
    ConversationOut,
    FeedbackRequest,
    MessageOut,
)
from app.schemas.common import Page
from app.schemas.rag import RAGResponse
from app.services.rag_service import RAGService
from app.utils.errors import AppError, NotFoundError
from app.utils.logging import get_logger

log = get_logger(__name__)
router = APIRouter(prefix="/chat", tags=["chat"])


@router.post("/query", response_model=RAGResponse, dependencies=[Depends(rate_limit_chat)])
async def query(body: ChatQueryRequest, ctx: WorkspaceViewer, session: DbSession) -> RAGResponse:
    return await RAGService(session).answer(
        workspace_id=ctx.workspace_id,
        user_id=ctx.user.id,
        question=body.question,
        conversation_id=body.conversation_id,
        filters=body.filters,
        use_cache=body.use_cache,
    )


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/stream", dependencies=[Depends(rate_limit_chat)])
async def stream(body: ChatQueryRequest, ctx: WorkspaceViewer) -> StreamingResponse:
    """Server-Sent Events.

    Emits ``stage`` events while the pipeline runs, then streams the *verified*
    answer as ``token`` events and finishes with a ``final`` event. Draft text is
    deliberately never streamed before verification, so users never see claims
    that are later rejected.
    """
    queue: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()

    async def on_event(event: str, data: dict[str, Any]) -> None:
        await queue.put((event, data))

    async def run() -> None:
        # Own session: the request-scoped one closes before the stream finishes.
        async with get_sessionmaker()() as session:
            try:
                response = await RAGService(session).answer(
                    workspace_id=ctx.workspace_id,
                    user_id=ctx.user.id,
                    question=body.question,
                    conversation_id=body.conversation_id,
                    filters=body.filters,
                    use_cache=body.use_cache,
                    on_event=on_event,
                )
                await queue.put(("__final__", response))
            except AppError as exc:
                await queue.put(("error", {"detail": exc.detail, "code": exc.code}))
            except Exception:
                log.exception("stream_failed")
                await queue.put(("error", {"detail": "Internal error while answering", "code": "internal_error"}))
            finally:
                await queue.put(("__done__", None))

    async def events() -> AsyncIterator[str]:
        task = asyncio.create_task(run())
        try:
            while True:
                event, data = await queue.get()
                if event == "__done__":
                    break
                if event == "__final__":
                    response: RAGResponse = data
                    words = response.answer.split(" ")
                    for i in range(0, len(words), 6):
                        piece = " ".join(words[i : i + 6]) + (" " if i + 6 < len(words) else "")
                        yield _sse("token", {"text": piece})
                        await asyncio.sleep(0)
                    yield _sse("final", response.model_dump(mode="json"))
                else:
                    yield _sse(event, data)
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/conversations", response_model=Page[ConversationOut])
async def list_conversations(
    ctx: WorkspaceViewer,
    session: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 30,
) -> Page[ConversationOut]:
    base = select(Conversation).where(
        Conversation.workspace_id == ctx.workspace_id, Conversation.user_id == ctx.user.id
    )
    total = await session.scalar(select(func.count()).select_from(base.subquery()))
    rows = await session.scalars(
        base.order_by(Conversation.updated_at.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    return Page(
        items=[ConversationOut.model_validate(c) for c in rows],
        total=int(total or 0),
        page=page,
        page_size=page_size,
    )


async def _owned_conversation(session: DbSession, ctx: WorkspaceViewer, conversation_id: uuid.UUID) -> Conversation:
    conv = await session.scalar(
        select(Conversation)
        .options(selectinload(Conversation.messages))
        .where(
            Conversation.id == conversation_id,
            Conversation.workspace_id == ctx.workspace_id,
            Conversation.user_id == ctx.user.id,
        )
    )
    if conv is None:
        raise NotFoundError("Conversation not found")
    return conv


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(conversation_id: uuid.UUID, ctx: WorkspaceViewer, session: DbSession) -> ConversationDetail:
    conv = await _owned_conversation(session, ctx, conversation_id)
    return ConversationDetail(
        id=conv.id,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[MessageOut.model_validate(m) for m in conv.messages],
    )


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_conversation(conversation_id: uuid.UUID, ctx: WorkspaceViewer, session: DbSession) -> None:
    conv = await _owned_conversation(session, ctx, conversation_id)
    await session.delete(conv)
    await session.commit()


@router.post("/messages/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT)
async def feedback(message_id: uuid.UUID, body: FeedbackRequest, ctx: WorkspaceViewer, session: DbSession) -> None:
    msg = await session.scalar(
        select(Message)
        .join(Conversation, Conversation.id == Message.conversation_id)
        .where(
            Message.id == message_id,
            Message.role == "assistant",
            Conversation.workspace_id == ctx.workspace_id,
            Conversation.user_id == ctx.user.id,
        )
    )
    if msg is None:
        raise NotFoundError("Message not found")
    existing = await session.scalar(
        select(UserFeedback).where(UserFeedback.message_id == message_id, UserFeedback.user_id == ctx.user.id)
    )
    if body.rating == 0:
        if existing:
            await session.delete(existing)
    elif existing:
        existing.rating, existing.comment = body.rating, body.comment
    else:
        session.add(UserFeedback(message_id=message_id, user_id=ctx.user.id, rating=body.rating, comment=body.comment))
    await session.commit()
