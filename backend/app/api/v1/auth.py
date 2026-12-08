from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select

from app.auth.dependencies import CurrentUser, DbSession, rate_limit_default
from app.auth.services import authenticate, create_access_token, register_user
from app.config import get_settings
from app.models import User, Workspace, WorkspaceMember, WorkspaceRole
from app.schemas.api import (
    LoginRequest,
    MemberAdd,
    MeResponse,
    RegisterRequest,
    TokenResponse,
    UserOut,
    WorkspaceCreate,
    WorkspaceOut,
)
from app.services.audit import record_audit
from app.utils.errors import ForbiddenError, NotFoundError
from app.utils.rate_limit import check_rate_limit, client_ip

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(rate_limit_default)],
)
async def register(body: RegisterRequest, session: DbSession, request: Request) -> TokenResponse:
    await check_rate_limit(f"register:{client_ip(request)}", get_settings().rate_limit_register_per_hour, 3600)
    user = await register_user(session, body.email, body.password, body.full_name)
    record_audit(session, "user.register", user_id=user.id, ip_address=client_ip(request))
    await session.commit()
    token, expires = create_access_token(user.id, user.role)
    return TokenResponse(access_token=token, expires_in=expires)


@router.post("/login", response_model=TokenResponse, dependencies=[Depends(rate_limit_default)])
async def login(body: LoginRequest, session: DbSession, request: Request) -> TokenResponse:
    # Brute-force protection per account and per IP.
    limit = get_settings().rate_limit_login_per_5min
    await check_rate_limit(f"login:{body.email.lower()}", limit, 300)
    await check_rate_limit(f"login-ip:{client_ip(request)}", limit * 3, 300)
    try:
        user = await authenticate(session, body.email, body.password)
    except Exception:
        record_audit(session, "user.login_failed", ip_address=client_ip(request), details={"email": body.email.lower()})
        await session.commit()
        raise
    record_audit(session, "user.login", user_id=user.id, ip_address=client_ip(request))
    await session.commit()
    token, expires = create_access_token(user.id, user.role)
    return TokenResponse(access_token=token, expires_in=expires)


@router.get("/me", response_model=MeResponse)
async def me(user: CurrentUser, session: DbSession) -> MeResponse:
    rows = await session.execute(
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user.id)
        .order_by(Workspace.created_at)
    )
    workspaces = [WorkspaceOut(id=ws.id, name=ws.name, role=role, created_at=ws.created_at) for ws, role in rows]
    return MeResponse(user=UserOut.model_validate(user), workspaces=workspaces)


@router.post("/workspaces", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
async def create_workspace(body: WorkspaceCreate, user: CurrentUser, session: DbSession) -> WorkspaceOut:
    ws = Workspace(name=body.name, owner_id=user.id)
    session.add(ws)
    await session.flush()
    session.add(WorkspaceMember(workspace_id=ws.id, user_id=user.id, role=WorkspaceRole.OWNER))
    record_audit(session, "workspace.create", user_id=user.id, workspace_id=ws.id)
    await session.commit()
    return WorkspaceOut(id=ws.id, name=ws.name, role=WorkspaceRole.OWNER, created_at=ws.created_at)


@router.post("/workspaces/{workspace_id}/members", status_code=status.HTTP_204_NO_CONTENT)
async def add_member(workspace_id: uuid.UUID, body: MemberAdd, user: CurrentUser, session: DbSession) -> None:
    membership = await session.scalar(
        select(WorkspaceMember).where(WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == user.id)
    )
    if membership is None or membership.role != WorkspaceRole.OWNER:
        raise ForbiddenError("Only workspace owners can manage members")
    target = await session.scalar(select(User).where(User.email == body.email.lower()))
    if target is None:
        raise NotFoundError("User not found")
    existing = await session.scalar(
        select(WorkspaceMember).where(
            WorkspaceMember.workspace_id == workspace_id, WorkspaceMember.user_id == target.id
        )
    )
    if existing:
        existing.role = body.role
    else:
        session.add(WorkspaceMember(workspace_id=workspace_id, user_id=target.id, role=body.role))
    record_audit(
        session,
        "workspace.member_upsert",
        user_id=user.id,
        workspace_id=workspace_id,
        resource_type="user",
        resource_id=target.id,
        details={"role": body.role},
    )
    await session.commit()
