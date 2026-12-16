"""Tenant audit read API (RLS guarantees only the caller's tenant is returned)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select

from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, require_permission
from trust.shared.db import tenant_session

router = APIRouter(prefix="/api/v1", tags=["audit"])


@router.get("/audit-events")
def list_audit_events(
    request: Request,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    action: str | None = Query(None, max_length=120),
    resource_kind: str | None = Query(None, max_length=60),
    p: Principal = Depends(require_permission("audit.read")),
) -> dict[str, Any]:
    with tenant_session(p.tenant_id, get_ctx(request).engine, p.user_id) as s:
        q = select(AuditEvent)
        count_q = select(func.count()).select_from(AuditEvent)
        if action:
            q = q.where(AuditEvent.action == action)
            count_q = count_q.where(AuditEvent.action == action)
        if resource_kind:
            q = q.where(AuditEvent.resource_kind == resource_kind)
            count_q = count_q.where(AuditEvent.resource_kind == resource_kind)
        total = int(s.execute(count_q).scalar() or 0)
        rows = (
            s.execute(q.order_by(AuditEvent.occurred_at.desc()).offset(offset).limit(limit))
            .scalars()
            .all()
        )
        return {
            "total": total,
            "limit": limit,
            "offset": offset,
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
            ],
        }
