"""Platform administration: tenant registry only. No tenant business data is reachable here
(that data is row-level secured and this code never sets a tenant context)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select

from trust.platform.audit.service import record_platform_event, record_tenant_event
from trust.platform.authorization.models import MembershipRole, Role
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, require_platform_admin
from trust.platform.identity.models import AppUser
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session, unscoped_session
from trust.shared.errors import Forbidden, NotFound, ValidationFailed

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


class PrivilegedRoleAssignIn(BaseModel):
    justification: str = Field(min_length=10, max_length=500)


def _assign_privileged_role(
    *,
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    role_key: str,
    justification: str,
    request: Request,
    p: Principal,
) -> dict[str, Any]:
    if p.kind != "human":
        raise Forbidden("human platform administrator required")
    clean_j = justification.strip()
    if len(clean_j) < 10:
        raise ValidationFailed("justification must be at least 10 characters")

    ctx = get_ctx(request)
    with tenant_session(tenant_id, ctx.engine, p.user_id) as s:
        tenant = s.get(Tenant, tenant_id)
        if tenant is None or tenant.status != "active":
            raise NotFound("active tenant not found")
        member = s.get(Membership, membership_id)
        if member is None or member.status != "active" or member.user_kind != "internal":
            raise Forbidden("target membership must be an active internal member")
        user = s.get(AppUser, member.user_id)
        if user is None or user.status != "active":
            raise Forbidden("target user must be an active user")
        role = s.execute(
            select(Role).where(Role.tenant_id.is_(None), Role.key == role_key)
        ).scalar_one_or_none()
        if role is None:
            raise NotFound(f"{role_key} system role not found")

        existing = s.execute(
            select(MembershipRole).where(
                MembershipRole.membership_id == member.id,
                MembershipRole.role_id == role.id,
            )
        ).scalar_one_or_none()
        if existing is None:
            s.add(MembershipRole(membership_id=member.id, role_id=role.id, tenant_id=tenant_id))

        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=p.user_id,
            action=f"platform.{role_key}_assigned",
            resource_kind="membership",
            resource_id=member.id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={"justification": clean_j, "user_id": str(member.user_id)},
        )

    with unscoped_session(ctx.engine) as ps:
        record_platform_event(
            ps,
            actor_id=p.user_id,
            action=f"platform.{role_key}_assigned",
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={
                "tenant_id": str(tenant_id),
                "membership_id": str(membership_id),
                "justification": clean_j,
            },
        )
    return {
        "tenant_id": str(tenant_id),
        "membership_id": str(membership_id),
        "role": role_key,
        "assigned": True,
    }


def _revoke_privileged_role(
    *,
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    role_key: str,
    raw_reason: str,
    request: Request,
    p: Principal,
) -> dict[str, Any]:
    if p.kind != "human":
        raise Forbidden("human platform administrator required")
    clean_j = raw_reason.strip()
    if len(clean_j) < 10:
        raise ValidationFailed("justification/reason must be at least 10 characters")

    ctx = get_ctx(request)
    removed = False
    target_user_id: uuid.UUID | None = None
    with tenant_session(tenant_id, ctx.engine, p.user_id) as s:
        tenant = s.get(Tenant, tenant_id)
        if tenant is None or tenant.status != "active":
            raise NotFound("active tenant not found")
        member = s.get(Membership, membership_id)
        if member is None:
            raise NotFound("membership not found")
        target_user_id = member.user_id
        role = s.execute(
            select(Role).where(Role.tenant_id.is_(None), Role.key == role_key)
        ).scalar_one_or_none()
        if role is None:
            raise NotFound(f"{role_key} system role not found")

        existing = s.execute(
            select(MembershipRole).where(
                MembershipRole.membership_id == member.id,
                MembershipRole.role_id == role.id,
            )
        ).scalar_one_or_none()
        if existing is not None:
            s.delete(existing)
            removed = True

        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=p.user_id,
            action=f"platform.{role_key}_revoked",
            resource_kind="membership",
            resource_id=member.id,
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={
                "justification": clean_j,
                "user_id": str(target_user_id),
                "removed": removed,
            },
        )

    with unscoped_session(ctx.engine) as ps:
        record_platform_event(
            ps,
            actor_id=p.user_id,
            action=f"platform.{role_key}_revoked",
            outcome="success",
            correlation_id=p.correlation_id,
            metadata={
                "tenant_id": str(tenant_id),
                "membership_id": str(membership_id),
                "user_id": str(target_user_id),
                "justification": clean_j,
                "removed": removed,
            },
        )
    return {
        "tenant_id": str(tenant_id),
        "membership_id": str(membership_id),
        "role": role_key,
        "removed": removed,
    }


@router.post("/tenants/{tenant_id}/members/{membership_id}/vault-revealer")
def assign_vault_revealer(
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    body: PrivilegedRoleAssignIn,
    request: Request,
    p: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    """Platform Admin operation to assign the `vault_revealer` role to an eligible human."""
    return _assign_privileged_role(
        tenant_id=tenant_id,
        membership_id=membership_id,
        role_key="vault_revealer",
        justification=body.justification,
        request=request,
        p=p,
    )


@router.delete("/tenants/{tenant_id}/members/{membership_id}/vault-revealer")
def revoke_vault_revealer(
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    request: Request,
    reason: str | None = Query(default=None, max_length=500),
    body: PrivilegedRoleAssignIn | None = None,
    p: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    """Platform Admin operation to revoke ONLY the `vault_revealer` role from a member."""
    return _revoke_privileged_role(
        tenant_id=tenant_id,
        membership_id=membership_id,
        role_key="vault_revealer",
        raw_reason=body.justification if body is not None else (reason or ""),
        request=request,
        p=p,
    )


@router.post("/tenants/{tenant_id}/members/{membership_id}/compliance-officer")
def assign_compliance_officer(
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    body: PrivilegedRoleAssignIn,
    request: Request,
    p: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    """Platform Admin operation to assign the `compliance_officer` role to an eligible human."""
    return _assign_privileged_role(
        tenant_id=tenant_id,
        membership_id=membership_id,
        role_key="compliance_officer",
        justification=body.justification,
        request=request,
        p=p,
    )


@router.delete("/tenants/{tenant_id}/members/{membership_id}/compliance-officer")
def revoke_compliance_officer(
    tenant_id: uuid.UUID,
    membership_id: uuid.UUID,
    request: Request,
    reason: str | None = Query(default=None, max_length=500),
    body: PrivilegedRoleAssignIn | None = None,
    p: Principal = Depends(require_platform_admin),
) -> dict[str, Any]:
    """Platform Admin operation to revoke ONLY the `compliance_officer` role from a member."""
    return _revoke_privileged_role(
        tenant_id=tenant_id,
        membership_id=membership_id,
        role_key="compliance_officer",
        raw_reason=body.justification if body is not None else (reason or ""),
        request=request,
        p=p,
    )
