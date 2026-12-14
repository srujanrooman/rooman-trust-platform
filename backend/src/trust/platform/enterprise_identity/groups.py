"""Vault Groups, role mapping, access policies, and controlled item sharing."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select, text
from sqlalchemy.orm import Session

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.models import Role, RolePermission
from trust.platform.authorization.policy import Principal, authorize, can_grant
from trust.platform.context import PlatformContext
from trust.platform.enterprise_identity.models import (
    VaultGroup,
    VaultGroupItemShare,
    VaultGroupMember,
)
from trust.platform.identity.models import AppUser
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed


def _now() -> datetime:
    return datetime.now(UTC)


def _validate_group_roles(
    s: Session,
    actor: Principal,
    role_keys: list[str],
) -> list[str]:
    cleaned = sorted({r.strip() for r in role_keys if r and r.strip()})
    if not cleaned:
        return []
    roles = (
        s.execute(select(Role).where(Role.tenant_id.is_(None), Role.key.in_(cleaned)))
        .scalars()
        .all()
    )
    found_keys = {r.key for r in roles}
    missing = set(cleaned) - found_keys
    if missing:
        raise ValidationFailed(f"unknown role(s): {', '.join(sorted(missing))}")
    role_ids = [r.id for r in roles]
    perms = frozenset(
        s.execute(select(RolePermission.permission_key).where(RolePermission.role_id.in_(role_ids)))
        .scalars()
        .all()
    )
    # Prevent privilege escalation: actor must hold all mapped permissions,
    # and vault.item.reveal can NEVER be granted via group mapping.
    if "vault.item.reveal" in perms:
        raise Forbidden("vault.item.reveal cannot be assigned via group role mapping")
    if not can_grant(actor.permissions, perms):
        raise Forbidden("cannot map roles containing permissions you do not hold")
    return cleaned


def _group_to_dict(s: Session, g: VaultGroup) -> dict[str, Any]:
    members = s.execute(
        select(VaultGroupMember, Membership, AppUser)
        .join(Membership, Membership.id == VaultGroupMember.membership_id)
        .join(AppUser, AppUser.id == Membership.user_id)
        .where(VaultGroupMember.group_id == g.id)
        .order_by(AppUser.email.asc())
    ).all()
    shares = (
        s.execute(
            text(
                "SELECT vi.id AS item_id, vi.name AS item_name, vi.kind AS item_kind, "
                "sh.access_level AS access_level "
                "FROM vault_group_item_share sh "
                "JOIN vault_item vi ON vi.id = sh.item_id "
                "WHERE sh.group_id = :gid"
            ),
            {"gid": g.id},
        )
        .mappings()
        .all()
    )
    return {
        "id": str(g.id),
        "name": g.name,
        "description": g.description,
        "external_id": g.external_id,
        "source": g.source,
        "role_keys": list(g.role_keys or []),
        "policy": dict(g.policy_json or {}),
        "members": [
            {
                "membership_id": str(m.id),
                "user_id": str(u.id),
                "email": u.email,
                "display_name": u.display_name,
                "status": m.status,
            }
            for _, m, u in members
        ],
        "shares": [
            {
                "item_id": str(sh["item_id"]),
                "item_name": sh["item_name"],
                "item_kind": sh["item_kind"],
                "access_level": sh["access_level"],
            }
            for sh in shares
        ],
        "created_at": g.created_at.isoformat(),
        "updated_at": g.updated_at.isoformat(),
    }


def list_vault_groups(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "user.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        groups = s.scalars(select(VaultGroup).order_by(VaultGroup.name.asc())).all()
        return {"items": [_group_to_dict(s, g) for g in groups]}


def create_vault_group(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    description: str | None = None,
    role_keys: list[str] | None = None,
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    authorize(p, "role.assign")
    cleaned_name = name.strip()
    if len(cleaned_name) < 2:
        raise ValidationFailed("group name must be at least 2 characters")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        existing = s.scalar(select(VaultGroup).where(VaultGroup.name == cleaned_name))
        if existing is not None:
            raise Conflict("a Vault group with that name already exists")
        valid_roles = _validate_group_roles(s, p, role_keys or [])
        g = VaultGroup(
            tenant_id=p.tenant_id,
            name=cleaned_name,
            description=description.strip()[:500] if description else None,
            source="local",
            role_keys=valid_roles,
            policy_json=policy or {},
            created_by=p.user_id,
        )
        s.add(g)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="vault.group.created",
            resource_kind="vault_group",
            resource_id=g.id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"name": g.name, "role_keys": valid_roles},
        )
        return _group_to_dict(s, g)


def update_vault_group(
    ctx: PlatformContext,
    p: Principal,
    group_id: uuid.UUID,
    *,
    name: str | None = None,
    description: str | None = None,
    role_keys: list[str] | None = None,
    policy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    authorize(p, "role.assign")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("vault group not found")
        if name is not None:
            cleaned_name = name.strip()
            if len(cleaned_name) < 2:
                raise ValidationFailed("group name must be at least 2 characters")
            g.name = cleaned_name
        if description is not None:
            g.description = description.strip()[:500] or None
        if role_keys is not None:
            g.role_keys = _validate_group_roles(s, p, role_keys)
        if policy is not None:
            g.policy_json = policy
        g.updated_at = _now()
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="vault.group.updated",
            resource_kind="vault_group",
            resource_id=g.id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"role_keys": g.role_keys},
        )
        return _group_to_dict(s, g)


def delete_vault_group(ctx: PlatformContext, p: Principal, group_id: uuid.UUID) -> dict[str, Any]:
    authorize(p, "role.assign")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("vault group not found")
        s.execute(delete(VaultGroup).where(VaultGroup.id == group_id))
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="vault.group.deleted",
            resource_kind="vault_group",
            resource_id=group_id,
            outcome="ok",
            correlation_id=p.correlation_id,
        )
        return {"deleted": True}


def add_group_member(
    ctx: PlatformContext,
    p: Principal,
    group_id: uuid.UUID,
    *,
    membership_id: uuid.UUID,
) -> dict[str, Any]:
    authorize(p, "role.assign")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("vault group not found")
        m = s.get(Membership, membership_id)
        if m is None or m.tenant_id != p.tenant_id:
            raise NotFound("membership not found in tenant")
        if m.status != "active":
            raise ValidationFailed("cannot add inactive membership to group")
        existing = s.scalar(
            select(VaultGroupMember).where(
                VaultGroupMember.group_id == group_id,
                VaultGroupMember.membership_id == membership_id,
            )
        )
        if existing is None:
            s.add(
                VaultGroupMember(
                    tenant_id=p.tenant_id,
                    group_id=group_id,
                    membership_id=membership_id,
                    added_by=p.user_id,
                )
            )
            s.flush()
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                actor_kind=p.kind,
                action="vault.group.member_added",
                resource_kind="vault_group",
                resource_id=group_id,
                outcome="ok",
                correlation_id=p.correlation_id,
                metadata={"membership_id": str(membership_id)},
            )
        return _group_to_dict(s, g)


def remove_group_member(
    ctx: PlatformContext,
    p: Principal,
    group_id: uuid.UUID,
    *,
    membership_id: uuid.UUID,
) -> dict[str, Any]:
    authorize(p, "role.assign")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("vault group not found")
        s.execute(
            delete(VaultGroupMember).where(
                VaultGroupMember.group_id == group_id,
                VaultGroupMember.membership_id == membership_id,
            )
        )
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="vault.group.member_removed",
            resource_kind="vault_group",
            resource_id=group_id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"membership_id": str(membership_id)},
        )
        return _group_to_dict(s, g)


def share_item_with_group(
    ctx: PlatformContext,
    p: Principal,
    group_id: uuid.UUID,
    *,
    item_id: uuid.UUID,
    access_level: str = "read_meta",
) -> dict[str, Any]:
    authorize(p, "vault.item.grant")
    if access_level not in ("read_meta", "request_access"):
        raise ValidationFailed("access_level must be 'read_meta' or 'request_access'")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("vault group not found")
        item_exists = s.scalar(text("SELECT id FROM vault_item WHERE id = :id"), {"id": item_id})
        if item_exists is None:
            raise NotFound("vault item not found")
        existing = s.scalar(
            select(VaultGroupItemShare).where(
                VaultGroupItemShare.group_id == group_id,
                VaultGroupItemShare.item_id == item_id,
            )
        )
        if existing is not None:
            existing.access_level = access_level
        else:
            s.add(
                VaultGroupItemShare(
                    tenant_id=p.tenant_id,
                    group_id=group_id,
                    item_id=item_id,
                    access_level=access_level,
                    granted_by=p.user_id,
                )
            )
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="vault.group.item_shared",
            resource_kind="vault_group",
            resource_id=group_id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"item_id": str(item_id), "access_level": access_level},
        )
        return _group_to_dict(s, g)


def unshare_item_from_group(
    ctx: PlatformContext,
    p: Principal,
    group_id: uuid.UUID,
    *,
    item_id: uuid.UUID,
) -> dict[str, Any]:
    authorize(p, "vault.item.grant")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("vault group not found")
        s.execute(
            delete(VaultGroupItemShare).where(
                VaultGroupItemShare.group_id == group_id,
                VaultGroupItemShare.item_id == item_id,
            )
        )
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="vault.group.item_unshared",
            resource_kind="vault_group",
            resource_id=group_id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"item_id": str(item_id)},
        )
        return _group_to_dict(s, g)
