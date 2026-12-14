"""Tenancy HTTP API: members, invitations, current tenant."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, EmailStr, Field

from trust.platform.authorization.models import Role
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal, require_permission
from trust.platform.tenancy import service
from trust.platform.tenancy.models import Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound

router = APIRouter(prefix="/api/v1", tags=["tenancy"])


class InviteIn(BaseModel):
    email: EmailStr
    role_keys: list[str] = Field(min_length=1, max_length=10)


class RolesIn(BaseModel):
    role_keys: list[str] = Field(min_length=1, max_length=10)


class CustomRoleCreateIn(BaseModel):
    key: str = Field(min_length=2, max_length=41)
    name: str = Field(min_length=1, max_length=120)
    permissions: list[str] = Field(min_length=1)


class CustomRoleUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    permissions: list[str] | None = None


class StatusIn(BaseModel):
    status: str


class SettingsIn(BaseModel):
    vendor_four_eyes: bool | None = None
    contract_four_eyes: bool | None = None
    contract_approval_threshold: float | None = Field(default=None, ge=0)
    ai_routing_policy: str | None = None


def _member(m: service.MemberView) -> dict[str, Any]:
    return {
        "membership_id": str(m.membership_id),
        "user_id": str(m.user_id),
        "email": m.email,
        "display_name": m.display_name,
        "status": m.status,
        "user_kind": m.user_kind,
        "roles": m.role_keys,
    }


def _invitation(i: service.InvitationView) -> dict[str, Any]:
    return {
        "id": str(i.id),
        "email": i.email,
        "roles": i.role_keys,
        "expires_at": i.expires_at.isoformat(),
        "status": i.status,
    }


@router.get("/tenants/current")
def current_tenant(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    with tenant_session(p.tenant_id, get_ctx(request).engine, p.user_id) as s:
        t = s.get(Tenant, p.tenant_id)
        if t is None:
            raise NotFound("organization not found")
        return {
            "id": str(t.id),
            "name": t.name,
            "slug": t.slug,
            "status": t.status,
            "vendor_four_eyes": t.vendor_four_eyes,
            "contract_four_eyes": t.contract_four_eyes,
            "contract_approval_threshold": float(t.contract_approval_threshold),
            "ai_routing_policy": t.ai_routing_policy,
        }


@router.put("/tenants/current/settings")
def update_settings(
    body: SettingsIn, request: Request, p: Principal = Depends(require_permission("tenant.admin"))
) -> dict[str, Any]:
    return dict(
        service.update_tenant_settings(
            get_ctx(request),
            p,
            vendor_four_eyes=body.vendor_four_eyes,
            contract_four_eyes=body.contract_four_eyes,
            contract_approval_threshold=body.contract_approval_threshold,
            ai_routing_policy=body.ai_routing_policy,
        )
    )


@router.get("/members")
def list_members(request: Request, p: Principal = Depends(require_permission("user.read"))) -> Any:
    return {"items": [_member(m) for m in service.list_members(get_ctx(request), p)]}


@router.put("/members/{membership_id}/roles")
def set_roles(
    membership_id: uuid.UUID,
    body: RolesIn,
    request: Request,
    p: Principal = Depends(require_permission("role.assign")),
) -> dict[str, Any]:
    return _member(service.set_member_roles(get_ctx(request), p, membership_id, body.role_keys))


@router.put("/members/{membership_id}/status")
def set_status(
    membership_id: uuid.UUID,
    body: StatusIn,
    request: Request,
    p: Principal = Depends(require_permission("user.manage")),
) -> dict[str, Any]:
    return _member(service.set_member_status(get_ctx(request), p, membership_id, body.status))


@router.get("/invitations")
def list_invitations(
    request: Request, p: Principal = Depends(require_permission("user.read"))
) -> dict[str, Any]:
    return {"items": [_invitation(i) for i in service.list_invitations(get_ctx(request), p)]}


@router.post("/invitations", status_code=201)
def create_invitation(
    body: InviteIn, request: Request, p: Principal = Depends(require_permission("user.invite"))
) -> dict[str, Any]:
    return _invitation(service.create_invitation(get_ctx(request), p, body.email, body.role_keys))


@router.delete("/invitations/{invitation_id}", status_code=204)
def revoke_invitation(
    invitation_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(require_permission("user.invite")),
) -> Response:
    service.revoke_invitation(get_ctx(request), p, invitation_id)
    return Response(status_code=204)


@router.get("/roles")
def list_roles(
    request: Request, p: Principal = Depends(require_permission("role.read"))
) -> dict[str, Any]:
    from sqlalchemy import select

    from trust.platform.authorization.models import RolePermission

    with tenant_session(p.tenant_id, get_ctx(request).engine, p.user_id) as s:
        roles = s.execute(select(Role).order_by(Role.key)).scalars().all()
        out = []
        for r in roles:
            perms = (
                s.execute(
                    select(RolePermission.permission_key)
                    .where(RolePermission.role_id == r.id)
                    .order_by(RolePermission.permission_key)
                )
                .scalars()
                .all()
            )
            out.append(
                {
                    "id": str(r.id),
                    "key": r.key,
                    "name": r.name,
                    "is_system": r.tenant_id is None,
                    "permissions": list(perms),
                }
            )
        return {"items": out}


@router.get("/permissions")
def list_permissions(
    p: Principal = Depends(require_permission("role.read")),
) -> dict[str, Any]:
    _ = p
    return {"items": service.list_permissions_catalogue()}


@router.post("/roles", status_code=201)
def create_role(
    body: CustomRoleCreateIn,
    request: Request,
    p: Principal = Depends(require_permission("role.assign")),
) -> dict[str, Any]:
    return service.create_custom_role(
        get_ctx(request), p, key=body.key, name=body.name, permissions=body.permissions
    )


@router.put("/roles/{role_id}")
def update_role(
    role_id: uuid.UUID,
    body: CustomRoleUpdateIn,
    request: Request,
    p: Principal = Depends(require_permission("role.assign")),
) -> dict[str, Any]:
    return service.update_custom_role(
        get_ctx(request), p, role_id, name=body.name, permissions=body.permissions
    )


@router.delete("/roles/{role_id}")
def delete_role(
    role_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(require_permission("role.assign")),
) -> dict[str, Any]:
    return service.delete_custom_role(get_ctx(request), p, role_id)
