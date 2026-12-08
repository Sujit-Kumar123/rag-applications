from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from app.auth.dependencies import AdminUser, DbSession
from app.models import (
    AuditLog,
    Conversation,
    Document,
    DocumentChunk,
    Message,
    User,
    UserFeedback,
    VerificationResult,
    Workspace,
)
from app.schemas.api import AdminStats, AuditLogOut, UserOut, UserRoleUpdate
from app.schemas.common import Page
from app.services.audit import record_audit
from app.utils.errors import NotFoundError, ValidationError

router = APIRouter(prefix="/admin", tags=["admin"])


async def _count(session: DbSession, model: Any, *where: Any) -> int:
    return int(await session.scalar(select(func.count()).select_from(model).where(*where)) or 0)


@router.get("/stats", response_model=AdminStats)
async def stats(_: AdminUser, session: DbSession) -> AdminStats:
    by_status = dict((await session.execute(select(Document.status, func.count()).group_by(Document.status))).all())
    ver_status = dict(
        (
            await session.execute(select(VerificationResult.status, func.count()).group_by(VerificationResult.status))
        ).all()
    )
    total_ver = sum(ver_status.values())
    abstained = ver_status.get("insufficient_evidence", 0) + ver_status.get("rejected", 0)
    avg_f = await session.scalar(
        select(func.avg(VerificationResult.faithfulness_score)).where(
            VerificationResult.status.not_in(["insufficient_evidence"])
        )
    )
    return AdminStats(
        users=await _count(session, User),
        workspaces=await _count(session, Workspace),
        documents=sum(by_status.values()),
        documents_by_status=by_status,
        chunks=await _count(session, DocumentChunk),
        conversations=await _count(session, Conversation),
        messages=await _count(session, Message),
        verification_by_status=ver_status,
        needs_review=await _count(session, VerificationResult, VerificationResult.needs_human_review.is_(True)),
        feedback_positive=await _count(session, UserFeedback, UserFeedback.rating > 0),
        feedback_negative=await _count(session, UserFeedback, UserFeedback.rating < 0),
        abstention_rate=round(abstained / total_ver, 4) if total_ver else 0.0,
        avg_faithfulness=round(float(avg_f), 4) if avg_f is not None else None,
    )


@router.get("/users", response_model=list[UserOut])
async def list_users(_: AdminUser, session: DbSession) -> list[UserOut]:
    rows = await session.scalars(select(User).order_by(User.created_at))
    return [UserOut.model_validate(u) for u in rows]


@router.patch("/users/{user_id}", response_model=UserOut)
async def update_user(user_id: uuid.UUID, body: UserRoleUpdate, admin: AdminUser, session: DbSession) -> UserOut:
    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundError("User not found")
    if user.id == admin.id and (body.role != "admin" or body.is_active is False):
        raise ValidationError("Administrators cannot demote or deactivate themselves")
    user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    record_audit(
        session,
        "admin.user_update",
        user_id=admin.id,
        resource_type="user",
        resource_id=user.id,
        details=body.model_dump(),
    )
    await session.commit()
    await session.refresh(user)
    return UserOut.model_validate(user)


@router.get("/audit-logs", response_model=Page[AuditLogOut])
async def audit_logs(
    _: AdminUser,
    session: DbSession,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[AuditLogOut]:
    total = await _count(session, AuditLog)
    rows = await session.scalars(
        select(AuditLog).order_by(AuditLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    )
    return Page(items=[AuditLogOut.model_validate(r) for r in rows], total=total, page=page, page_size=page_size)


@router.get("/reviews")
async def review_queue(_: AdminUser, session: DbSession) -> list[dict[str, Any]]:
    rows = await session.scalars(
        select(VerificationResult)
        .where(VerificationResult.needs_human_review.is_(True))
        .order_by(VerificationResult.created_at.desc())
        .limit(200)
    )
    return [
        {
            "id": str(r.id),
            "workspace_id": str(r.workspace_id),
            "question": r.question,
            "answer": r.answer,
            "faithfulness_score": r.faithfulness_score,
            "status": r.status,
            "confidence": r.confidence,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
