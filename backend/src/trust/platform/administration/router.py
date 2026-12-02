"""Platform administration: tenant registry only. No tenant business data is reachable here
(that data is row-level secured and this code never sets a tenant context)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from trust.platform.audit.service import record_platform_event
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, require_platform_admin
from trust.platform.tenancy.models import Tenant
from trust.shared.db import unscoped_session
from trust.shared.errors import NotFound

router = APIRouter(prefix="/api/v1/platform", tags=["platform-admin"])


def _view(t: Tenant) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "name": t.name,
        "slug": t.slug,
        "status": t.status,
        "created_at": t.created_at.isoformat(),
    }


@router.get("/tenants")
def list_tenants(
    request: Request, _: Principal = Depends(require_platform_admin)
) -> dict[str, Any]:
    with unscoped_session(get_ctx(request).engine) as s:
        rows = s.execute(select(Tenant).order_by(Tenant.created_at)).scalars().all()
        return {"items": [_view(t) for t in rows]}


def _set_status(
    request: Request, p: Principal, tenant_id: uuid.UUID, status: str
) -> dict[str, Any]:
    with unscoped_session(get_ctx(request).engine) as s:
        t = s.get(Tenant, tenant_id)
        if t is None:
            raise NotFound("tenant not found")
        t.status = status
        record_platform_event(
            s,
            actor_id=p.user_id,
            action=f"platform.tenant_{status}",
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"tenant_id": str(tenant_id)},
        )
        s.flush()
        return _view(t)


@router.post("/tenants/{tenant_id}/suspend")
def suspend(
    tenant_id: uuid.UUID, request: Request, p: Principal = Depends(require_platform_admin)
) -> dict[str, Any]:
    return _set_status(request, p, tenant_id, "suspended")


@router.post("/tenants/{tenant_id}/reactivate")
def reactivate(
    tenant_id: uuid.UUID, request: Request, p: Principal = Depends(require_platform_admin)
) -> dict[str, Any]:
    return _set_status(request, p, tenant_id, "active")
