"""Audit logging of security-relevant actions."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog
from app.utils.logging import get_logger

log = get_logger("audit")


def record_audit(
    session: AsyncSession,
    action: str,
    *,
    user_id: uuid.UUID | None = None,
    workspace_id: uuid.UUID | None = None,
    resource_type: str | None = None,
    resource_id: str | uuid.UUID | None = None,
    ip_address: str | None = None,
    details: dict[str, Any] | None = None,
) -> None:
    """Adds an audit row to the session; the caller's commit persists it atomically."""
    session.add(
        AuditLog(
            action=action,
            user_id=user_id,
            workspace_id=workspace_id,
            resource_type=resource_type,
            resource_id=str(resource_id) if resource_id else None,
            ip_address=ip_address,
            details=details or {},
        )
    )
    log.info(
        "audit",
        action=action,
        user_id=str(user_id) if user_id else None,
        workspace_id=str(workspace_id) if workspace_id else None,
        resource_type=resource_type,
        resource_id=str(resource_id) if resource_id else None,
    )
