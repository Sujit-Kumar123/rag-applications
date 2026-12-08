"""FastAPI dependencies for authentication, RBAC and workspace authorization."""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.services import decode_access_token
from app.config import get_settings
from app.database import get_db
from app.models import WORKSPACE_ROLE_RANK, User, UserRole, WorkspaceMember, WorkspaceRole
from app.utils.errors import AuthenticationError, ForbiddenError, ValidationError
from app.utils.rate_limit import check_rate_limit, client_ip

bearer = HTTPBearer(auto_error=False)

DbSession = Annotated[AsyncSession, Depends(get_db)]


async def get_current_user(
    session: DbSession,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AuthenticationError("Not authenticated")
    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise AuthenticationError("Invalid token subject") from exc
    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise AuthenticationError("User not found or inactive")
    return user


CurrentUser = Annotated[User, Depends(get_current_user)]


async def require_admin(user: CurrentUser) -> User:
    if user.role != UserRole.ADMIN:
        raise ForbiddenError("Administrator role required")
    return user


AdminUser = Annotated[User, Depends(require_admin)]


@dataclass(frozen=True)
class WorkspaceContext:
    user: User
    workspace_id: uuid.UUID
    role: WorkspaceRole

    def can(self, minimum: WorkspaceRole) -> bool:
        return WORKSPACE_ROLE_RANK[self.role] >= WORKSPACE_ROLE_RANK[minimum]


def workspace_access(
    minimum: WorkspaceRole = WorkspaceRole.VIEWER,
) -> Callable[..., Awaitable[WorkspaceContext]]:
    """Resolve the ``X-Workspace-ID`` header and enforce membership + minimum role.

    Every workspace-scoped query in the services filters by the returned
    ``workspace_id``, which is how cross-workspace isolation is guaranteed.
    """

    async def dependency(
        session: DbSession,
        user: CurrentUser,
        x_workspace_id: Annotated[str | None, Header(alias="X-Workspace-ID")] = None,
    ) -> WorkspaceContext:
        if not x_workspace_id:
            raise ValidationError("X-Workspace-ID header is required")
        try:
            workspace_id = uuid.UUID(x_workspace_id)
        except ValueError as exc:
            raise ValidationError("X-Workspace-ID must be a UUID") from exc
        member = await session.scalar(
            select(WorkspaceMember).where(
                WorkspaceMember.workspace_id == workspace_id,
                WorkspaceMember.user_id == user.id,
            )
        )
        if member is None:
            # Same response whether the workspace exists or not.
            raise ForbiddenError("You do not have access to this workspace")
        ctx = WorkspaceContext(user=user, workspace_id=workspace_id, role=WorkspaceRole(member.role))
        if not ctx.can(minimum):
            raise ForbiddenError(f"Workspace role '{minimum}' or higher required")
        return ctx

    return dependency


WorkspaceViewer = Annotated[WorkspaceContext, Depends(workspace_access(WorkspaceRole.VIEWER))]
WorkspaceEditor = Annotated[WorkspaceContext, Depends(workspace_access(WorkspaceRole.EDITOR))]
WorkspaceOwner = Annotated[WorkspaceContext, Depends(workspace_access(WorkspaceRole.OWNER))]


async def rate_limit_default(request: Request) -> None:
    await check_rate_limit(f"ip:{client_ip(request)}", get_settings().rate_limit_per_minute)


async def rate_limit_chat(user: CurrentUser) -> None:
    await check_rate_limit(f"chat:{user.id}", get_settings().rate_limit_chat_per_minute)
