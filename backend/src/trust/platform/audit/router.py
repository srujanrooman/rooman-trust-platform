"""Tenant audit read API (RLS guarantees only the caller's tenant is returned)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select

from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, require_permission
from trust.shared.db import tenant_session

router = APIRouter(prefix="/api/v1", tags=["audit"])


@router.get("/audit-events")
def list_audit_events(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    action: str | None = Query(None, max_length=120),
    p: Principal = Depends(require_permission("audit.read")),
) -> dict[str, Any]:
    with tenant_session(p.tenant_id, get_ctx(request).engine, p.user_id) as s:
        q = select(AuditEvent).order_by(AuditEvent.occurred_at.desc()).limit(limit)
        if action:
            q = q.where(AuditEvent.action == action)
        rows = s.execute(q).scalars().all()
        return {
            "items": [
                {
                    "id": str(e.id),
                    "occurred_at": e.occurred_at.isoformat(),
                    "actor_id": str(e.actor_id) if e.actor_id else None,
                    "action": e.action,
                    "resource_kind": e.resource_kind,
                    "resource_id": str(e.resource_id) if e.resource_id else None,
                    "outcome": e.outcome,
                    "metadata": e.event_metadata,
                }
                for e in rows
            ]
        }
