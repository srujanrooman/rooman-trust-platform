"""Tenancy use-cases: organization registration, invitations, members, role assignment."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trust.platform.audit.service import record_platform_event, record_tenant_event
from trust.platform.authorization.catalogue import ADMIN_ROLE
from trust.platform.authorization.models import MembershipRole, Role, RolePermission
from trust.platform.authorization.policy import Principal, can_grant
from trust.platform.context import PlatformContext
from trust.platform.identity import service as identity
from trust.platform.identity.mailer import Email
from trust.platform.identity.models import AppUser, ExternalIdentity
from trust.platform.identity.oidc import validate_id_token
from trust.platform.identity.passwords import (
    hash_password,
    validate_password_policy,
    verify_password,
)
from trust.platform.identity.tokens import new_secret, sha256_hex
from trust.platform.tenancy.models import Invitation, Membership, Tenant
from trust.shared.db import tenant_session, unscoped_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed


def _now() -> datetime:
    return datetime.now(UTC)


def _slugify(name: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40] or "org"
    return f"{base}-{uuid.uuid4().hex[:6]}"


def _system_roles(s: Session, keys: list[str]) -> dict[str, Role]:
    rows = s.execute(select(Role).where(Role.tenant_id.is_(None), Role.key.in_(keys))).scalars()
    found = {r.key: r for r in rows}
    missing = set(keys) - set(found)
    if missing:
        raise ValidationFailed(f"unknown role(s): {', '.join(sorted(missing))}")
    return found


def _role_permissions(s: Session, role_ids: list[uuid.UUID]) -> frozenset[str]:
    if not role_ids:
        return frozenset()
    return frozenset(
        s.execute(select(RolePermission.permission_key).where(RolePermission.role_id.in_(role_ids)))
        .scalars()
        .all()
    )


# ---------------------------------------------------------------- registration


def register_organization(
    ctx: PlatformContext,
    email: str,
    password: str,
    display_name: str,
    organization_name: str,
    correlation_id: str,
) -> None:
    """Creates user + tenant + admin membership atomically. The caller always receives the
    same answer whether or not the email already existed (no account enumeration)."""
    email = identity.normalize_email(email)
    validate_password_policy(password, email, ctx.settings.password_min_length)
    pw_hash = hash_password(password)  # hashed outside the transaction (slow by design)
    tenant_id = uuid.uuid4()
    existing_notice: Email | None = None
    with unscoped_session(ctx.engine) as s:
        exists = s.execute(select(AppUser.id).where(AppUser.email == email)).scalar_one_or_none()
        if exists is not None:
            record_platform_event(
                s,
                actor_id=exists,
                action="auth.register_duplicate",
                outcome="failure",
                correlation_id=correlation_id,
            )
            existing_notice = Email(
                email,
                "Rooman Trust sign-up attempt",
                "Someone tried to register this email. If it was you, sign in or reset your "
                "password instead.",
            )
    if existing_notice is not None:
        ctx.mailer.send(existing_notice)
        return
    user_id = uuid.uuid4()
    with tenant_session(tenant_id, ctx.engine, user_id) as s:
        s.add(Tenant(id=tenant_id, slug=_slugify(organization_name), name=organization_name))
        user = AppUser(
            id=user_id,
            email=email,
            display_name=display_name,
            password_hash=pw_hash,
            email_verified=False,
        )
        s.add(user)
        s.flush()
        member = Membership(tenant_id=tenant_id, user_id=user_id)
        s.add(member)
        s.flush()
        admin = _system_roles(s, [ADMIN_ROLE])[ADMIN_ROLE]
        s.add(MembershipRole(membership_id=member.id, role_id=admin.id, tenant_id=tenant_id))
        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=user_id,
            action="tenant.created",
            resource_kind="tenant",
            resource_id=tenant_id,
            outcome="success",
            correlation_id=correlation_id,
        )
        if ctx.settings.require_email_verification:
            identity.send_verification_email(ctx, s, user)


# ----------------------------------------------------------------- invitations


@dataclass(frozen=True)
class InvitationView:
    id: uuid.UUID
    email: str
    role_keys: list[str]
    expires_at: datetime
    status: str


def _invitation_status(inv: Invitation) -> str:
    if inv.used_at is not None:
        return "accepted"
    if inv.revoked_at is not None:
        return "revoked"
    if inv.expires_at <= _now():
        return "expired"
    return "pending"


def create_invitation(
    ctx: PlatformContext,
    actor: Principal,
    email: str,
    role_keys: list[str],
    vendor_id: uuid.UUID | None = None,
) -> InvitationView:
    """`vendor_id` marks an external vendor invitation: the role is fixed to external_vendor
    (low-privilege, vendor-scoped), so the usual escalation subset check is not applied."""
    if vendor_id is not None and role_keys != ["external_vendor"]:
        raise ValidationFailed("vendor invitations carry exactly the external_vendor role")
    if vendor_id is None and "external_vendor" in role_keys:
        # external_vendor is only meaningful bound to a vendor record (vendor-scoped access).
        raise ValidationFailed(
            "the external_vendor role can only be granted via a vendor invitation"
        )
    email = identity.normalize_email(email)
    if not role_keys:
        raise ValidationFailed("at least one role is required")
    secret = new_secret()
    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        roles = _system_roles(s, role_keys)
        granted = _role_permissions(s, [r.id for r in roles.values()])
        if vendor_id is None and not can_grant(actor.permissions, granted):
            raise Forbidden("cannot invite with a role that exceeds your own permissions")
        already = s.execute(
            select(Membership.id)
            .join(AppUser, AppUser.id == Membership.user_id)
            .where(AppUser.email == email, Membership.status != "removed")
        ).first()
        if already is not None:
            raise Conflict("that person is already a member")
        inv = Invitation(
            tenant_id=actor.tenant_id,
            email=email,
            role_keys=sorted(role_keys),
            token_hash=sha256_hex(secret),
            invited_by=actor.user_id,
            vendor_id=vendor_id,
            expires_at=_now() + timedelta(seconds=ctx.settings.invitation_ttl_seconds),
        )
        s.add(inv)
        s.flush()
        tenant = s.get(Tenant, actor.tenant_id)
        token = f"{actor.tenant_id}.{secret}"
        link = f"{ctx.settings.app_base_url}/accept-invitation?token={token}"
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            action="invitation.created",
            resource_kind="invitation",
            resource_id=inv.id,
            outcome="success",
            correlation_id=actor.correlation_id,
            metadata={
                "roles": sorted(role_keys),
                "vendor_id": str(vendor_id) if vendor_id else None,
            },
        )
        view = InvitationView(inv.id, email, inv.role_keys, inv.expires_at, "pending")
        org = tenant.name if tenant else "an organization"
    ctx.mailer.send(
        Email(email, f"You are invited to {org} on Rooman Trust", f"Accept invitation: {link}")
    )
    return view


def list_invitations(ctx: PlatformContext, actor: Principal) -> list[InvitationView]:
    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        rows = s.execute(select(Invitation).order_by(Invitation.created_at.desc())).scalars()
        return [
            InvitationView(i.id, i.email, list(i.role_keys), i.expires_at, _invitation_status(i))
            for i in rows
        ]


def revoke_invitation(ctx: PlatformContext, actor: Principal, invitation_id: uuid.UUID) -> None:
    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        inv = s.get(Invitation, invitation_id)
        if inv is None:
            raise NotFound("invitation not found")
        if inv.used_at is not None:
            raise Conflict("invitation already accepted")
        inv.revoked_at = _now()
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            action="invitation.revoked",
            resource_kind="invitation",
            resource_id=inv.id,
            outcome="success",
            correlation_id=actor.correlation_id,
        )


def accept_invitation(
    ctx: PlatformContext,
    token: str,
    *,
    display_name: str | None,
    password: str | None,
    id_token: str | None,
    correlation_id: str,
) -> identity.IssuedSession:
    bad = ValidationFailed("invitation is invalid, expired or already used", code="TOKEN_INVALID")
    tenant_text, _, secret = token.partition(".")
    try:
        tenant_id = uuid.UUID(tenant_text)
    except ValueError as exc:
        raise bad from exc
    if not secret or (password is None) == (id_token is None):
        raise bad if not secret else ValidationFailed("provide either a password or an id_token")

    ext = validate_id_token(id_token, ctx.issuers, ctx.jwks_provider) if id_token else None
    user_id: uuid.UUID | None = None
    with tenant_session(tenant_id, ctx.engine) as s:
        inv = s.execute(
            select(Invitation).where(Invitation.token_hash == sha256_hex(secret)).with_for_update()
        ).scalar_one_or_none()
        if (
            inv is None
            or inv.used_at is not None
            or inv.revoked_at is not None
            or inv.expires_at <= _now()
        ):
            raise bad
        user = s.execute(select(AppUser).where(AppUser.email == inv.email)).scalar_one_or_none()
        if user is None:
            if ext is not None:
                # Identity provider must vouch for the SAME verified email as the invitation.
                if not ext.email_verified or (ext.email or "").lower() != inv.email:
                    raise Forbidden("external identity does not match the invited email")
                user = AppUser(
                    email=inv.email,
                    display_name=display_name or ext.name or inv.email,
                    password_hash=None,
                    email_verified=True,
                )
                s.add(user)
                s.flush()
                s.add(ExternalIdentity(user_id=user.id, issuer=ext.issuer, subject=ext.subject))
            else:
                assert password is not None
                validate_password_policy(password, inv.email, ctx.settings.password_min_length)
                user = AppUser(
                    email=inv.email,
                    display_name=display_name or inv.email,
                    password_hash=hash_password(password),
                    email_verified=True,  # receiving the invitation email proves control
                )
                s.add(user)
                s.flush()
        else:
            # Existing account: must re-prove identity; never accept on the token alone.
            proven = False
            if password is not None and user.password_hash is not None:
                proven = verify_password(user.password_hash, password)
            elif ext is not None:
                link = s.execute(
                    select(ExternalIdentity).where(
                        ExternalIdentity.issuer == ext.issuer,
                        ExternalIdentity.subject == ext.subject,
                        ExternalIdentity.user_id == user.id,
                    )
                ).scalar_one_or_none()
                proven = link is not None
            if not proven:
                raise Forbidden("could not verify your identity for this invitation")
        member = s.execute(
            select(Membership).where(
                Membership.tenant_id == tenant_id, Membership.user_id == user.id
            )
        ).scalar_one_or_none()
        kind = "external" if inv.vendor_id else "internal"
        if member is None:
            member = Membership(
                tenant_id=tenant_id, user_id=user.id, user_kind=kind, vendor_id=inv.vendor_id
            )
            s.add(member)
        else:
            member.status = "active"
            member.user_kind = kind
            member.vendor_id = inv.vendor_id
        s.flush()
        roles = _system_roles(s, list(inv.role_keys))
        s.query(MembershipRole).filter(MembershipRole.membership_id == member.id).delete()
        for r in roles.values():
            s.add(MembershipRole(membership_id=member.id, role_id=r.id, tenant_id=tenant_id))
        inv.used_at = _now()
        user_id = user.id
        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=user_id,
            action="invitation.accepted",
            resource_kind="invitation",
            resource_id=inv.id,
            outcome="success",
            correlation_id=correlation_id,
            metadata={"vendor_id": str(inv.vendor_id) if inv.vendor_id else None},
        )
    return identity._start_session_for(  # noqa: SLF001 - same bounded context
        ctx, user_id, tenant_id, "oidc" if ext else "password", correlation_id
    )


# --------------------------------------------------------------------- members


@dataclass(frozen=True)
class MemberView:
    membership_id: uuid.UUID
    user_id: uuid.UUID
    email: str
    display_name: str
    status: str
    user_kind: str
    role_keys: list[str]


def _member_views(s: Session, membership_id: uuid.UUID | None = None) -> list[MemberView]:
    q = (
        select(Membership, AppUser)
        .join(AppUser, AppUser.id == Membership.user_id)
        .order_by(Membership.created_at)
    )
    if membership_id is not None:
        q = q.where(Membership.id == membership_id)
    out: list[MemberView] = []
    for m, u in s.execute(q).all():
        keys = (
            s.execute(
                select(Role.key)
                .join(MembershipRole, MembershipRole.role_id == Role.id)
                .where(MembershipRole.membership_id == m.id)
                .order_by(Role.key)
            )
            .scalars()
            .all()
        )
        out.append(
            MemberView(m.id, u.id, u.email, u.display_name, m.status, m.user_kind, list(keys))
        )
    return out


def list_members(ctx: PlatformContext, actor: Principal) -> list[MemberView]:
    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        return _member_views(s)


def _active_admin_count(s: Session) -> int:
    return int(
        s.execute(
            select(func.count(func.distinct(Membership.id)))
            .join(MembershipRole, MembershipRole.membership_id == Membership.id)
            .join(Role, Role.id == MembershipRole.role_id)
            .where(Membership.status == "active", Role.key == ADMIN_ROLE)
        ).scalar_one()
    )


def _target_member(s: Session, membership_id: uuid.UUID) -> Membership:
    m = s.get(Membership, membership_id)  # RLS: another tenant's id is simply not found
    if m is None:
        raise NotFound("member not found")
    return m


def _held_roles(s: Session, membership_id: uuid.UUID) -> list[Role]:
    return list(
        s.execute(
            select(Role)
            .join(MembershipRole, MembershipRole.role_id == Role.id)
            .where(MembershipRole.membership_id == membership_id)
        ).scalars()
    )


def set_member_roles(
    ctx: PlatformContext, actor: Principal, membership_id: uuid.UUID, role_keys: list[str]
) -> MemberView:
    if not role_keys:
        raise ValidationFailed("at least one role is required")
    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        target = _target_member(s, membership_id)
        if (target.user_kind == "external") != (role_keys == ["external_vendor"]):
            raise ValidationFailed(
                "external vendor users keep the external_vendor role only; internal members cannot receive it"
            )
        new_roles = _system_roles(s, role_keys)
        held = _held_roles(s, target.id)
        needed = _role_permissions(s, [r.id for r in new_roles.values()] + [r.id for r in held])
        if not can_grant(actor.permissions, needed):
            raise Forbidden("cannot change roles beyond your own permissions")
        removing_admin = any(r.key == ADMIN_ROLE for r in held) and ADMIN_ROLE not in role_keys
        if removing_admin and target.status == "active" and _active_admin_count(s) <= 1:
            raise Conflict("cannot remove the last active administrator", code="LAST_ADMIN")
        s.query(MembershipRole).filter(MembershipRole.membership_id == target.id).delete()
        for r in new_roles.values():
            s.add(MembershipRole(membership_id=target.id, role_id=r.id, tenant_id=actor.tenant_id))
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            action="membership.roles_changed",
            resource_kind="membership",
            resource_id=target.id,
            outcome="success",
            correlation_id=actor.correlation_id,
            metadata={"before": sorted(r.key for r in held), "after": sorted(role_keys)},
        )
        s.flush()
        return _member_views(s, target.id)[0]


def set_member_status(
    ctx: PlatformContext, actor: Principal, membership_id: uuid.UUID, status: str
) -> MemberView:
    if status not in {"active", "suspended", "removed"}:
        raise ValidationFailed("status must be active, suspended or removed")
    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        target = _target_member(s, membership_id)
        if target.user_id == actor.user_id:
            raise Conflict("you cannot change your own membership status")
        held = _held_roles(s, target.id)
        if not can_grant(actor.permissions, _role_permissions(s, [r.id for r in held])):
            raise Forbidden("cannot manage a member with permissions beyond your own")
        was_admin = any(r.key == ADMIN_ROLE for r in held)
        if (
            status != "active"
            and was_admin
            and target.status == "active"
            and _active_admin_count(s) <= 1
        ):
            raise Conflict("cannot remove the last active administrator", code="LAST_ADMIN")
        previous = target.status
        target.status = status
        target.updated_at = _now()
        if status != "active":
            identity.revoke_sessions(s, target.user_id, f"membership_{status}", actor.tenant_id)
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            action=f"membership.{status}",
            resource_kind="membership",
            resource_id=target.id,
            outcome="success",
            correlation_id=actor.correlation_id,
            metadata={"previous": previous},
        )
        s.flush()
        return _member_views(s, target.id)[0]


def update_tenant_settings(
    ctx: PlatformContext,
    actor: Principal,
    vendor_four_eyes: bool | None = None,
    *,
    contract_four_eyes: bool | None = None,
    contract_approval_threshold: float | None = None,
    ai_routing_policy: str | None = None,
) -> dict[str, object]:
    from decimal import Decimal

    if ai_routing_policy is not None and ai_routing_policy not in ("private_only", "cloud_allowed"):
        raise ValidationFailed("ai_routing_policy must be 'private_only' or 'cloud_allowed'")

    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        tenant = s.get(Tenant, actor.tenant_id)
        if tenant is None:
            raise NotFound("organization not found")
        changes: dict[str, object] = {}
        if vendor_four_eyes is not None:
            changes["vendor_four_eyes"] = {
                "before": tenant.vendor_four_eyes,
                "after": vendor_four_eyes,
            }
            tenant.vendor_four_eyes = vendor_four_eyes
        if contract_four_eyes is not None:
            changes["contract_four_eyes"] = {
                "before": tenant.contract_four_eyes,
                "after": contract_four_eyes,
            }
            tenant.contract_four_eyes = contract_four_eyes
        if contract_approval_threshold is not None:
            dec = Decimal(str(round(contract_approval_threshold, 2)))
            changes["contract_approval_threshold"] = {
                "before": float(tenant.contract_approval_threshold),
                "after": float(dec),
            }
            tenant.contract_approval_threshold = dec
        if ai_routing_policy is not None:
            changes["ai_routing_policy"] = {
                "before": tenant.ai_routing_policy,
                "after": ai_routing_policy,
            }
            tenant.ai_routing_policy = ai_routing_policy
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            action="tenant.settings_changed",
            resource_kind="tenant",
            resource_id=actor.tenant_id,
            outcome="success",
            correlation_id=actor.correlation_id,
            metadata=changes,
        )
        return {
            "vendor_four_eyes": tenant.vendor_four_eyes,
            "contract_four_eyes": tenant.contract_four_eyes,
            "contract_approval_threshold": float(tenant.contract_approval_threshold),
            "ai_routing_policy": tenant.ai_routing_policy,
        }


def list_permissions_catalogue() -> list[dict[str, str]]:
    from trust.platform.authorization.catalogue import PERMISSIONS

    return [{"key": k, "description": d} for k, d in sorted(PERMISSIONS.items())]


def _validate_custom_role_permissions(actor: Principal, perm_keys: list[str]) -> list[str]:
    from trust.platform.authorization.catalogue import _TENANT_ADMIN_EXCLUDED, PERMISSIONS

    clean = sorted({k.strip() for k in perm_keys if k.strip()})
    if not clean:
        raise ValidationFailed("at least one permission is required")
    unknown = [k for k in clean if k not in PERMISSIONS]
    if unknown:
        raise ValidationFailed(f"unknown permissions: {', '.join(unknown)}")
    if not actor.is_platform_admin:
        disallowed = [k for k in clean if k in _TENANT_ADMIN_EXCLUDED]
        if disallowed:
            raise Forbidden(f"cannot grant system-only permissions: {', '.join(disallowed)}")
    return clean


def create_custom_role(
    ctx: PlatformContext,
    actor: Principal,
    *,
    key: str,
    name: str,
    permissions: list[str],
) -> dict[str, Any]:
    import re

    from trust.platform.authorization.catalogue import ROLES

    clean_key = key.strip().lower()
    clean_name = name.strip()
    if not re.match(r"^[a-z][a-z0-9_]{1,40}$", clean_key):
        raise ValidationFailed("role key must match ^[a-z][a-z0-9_]{1,40}$")
    if clean_key in ROLES:
        raise Conflict("cannot override built-in system role key")
    if not clean_name or len(clean_name) > 120:
        raise ValidationFailed("role name must be 1 to 120 characters")
    clean_perms = _validate_custom_role_permissions(actor, permissions)

    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        existing = s.execute(
            select(Role).where(Role.tenant_id == actor.tenant_id, Role.key == clean_key)
        ).scalar_one_or_none()
        if existing is not None:
            raise Conflict("custom role key already exists in this organization")
        role = Role(tenant_id=actor.tenant_id, key=clean_key, name=clean_name)
        s.add(role)
        s.flush()
        for pk in clean_perms:
            s.add(RolePermission(role_id=role.id, permission_key=pk))
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            actor_kind=actor.kind,
            action="role.created",
            resource_kind="role",
            resource_id=role.id,
            outcome="ok",
            correlation_id=actor.correlation_id,
            metadata={"key": clean_key, "permissions": clean_perms},
        )
        s.flush()
        return {
            "id": str(role.id),
            "key": role.key,
            "name": role.name,
            "is_system": False,
            "permissions": clean_perms,
        }


def update_custom_role(
    ctx: PlatformContext,
    actor: Principal,
    role_id: uuid.UUID,
    *,
    name: str | None = None,
    permissions: list[str] | None = None,
) -> dict[str, Any]:
    from sqlalchemy import delete

    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        role = s.get(Role, role_id)
        if role is None:
            raise NotFound("role not found")
        if role.tenant_id is None:
            raise Forbidden("built-in system roles cannot be modified")
        if name is not None:
            clean_name = name.strip()
            if not clean_name or len(clean_name) > 120:
                raise ValidationFailed("role name must be 1 to 120 characters")
            role.name = clean_name
        if permissions is not None:
            clean_perms = _validate_custom_role_permissions(actor, permissions)
            s.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
            for pk in clean_perms:
                s.add(RolePermission(role_id=role.id, permission_key=pk))
        else:
            clean_perms = sorted(
                s.execute(
                    select(RolePermission.permission_key).where(RolePermission.role_id == role.id)
                )
                .scalars()
                .all()
            )
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            actor_kind=actor.kind,
            action="role.updated",
            resource_kind="role",
            resource_id=role.id,
            outcome="ok",
            correlation_id=actor.correlation_id,
            metadata={"key": role.key, "permissions": clean_perms},
        )
        s.flush()
        return {
            "id": str(role.id),
            "key": role.key,
            "name": role.name,
            "is_system": False,
            "permissions": clean_perms,
        }


def delete_custom_role(
    ctx: PlatformContext,
    actor: Principal,
    role_id: uuid.UUID,
) -> dict[str, Any]:
    from sqlalchemy import delete

    with tenant_session(actor.tenant_id, ctx.engine, actor.user_id) as s:
        role = s.get(Role, role_id)
        if role is None:
            raise NotFound("role not found")
        if role.tenant_id is None:
            raise Forbidden("built-in system roles cannot be deleted")
        role_key = role.key
        s.execute(delete(MembershipRole).where(MembershipRole.role_id == role.id))
        s.execute(delete(RolePermission).where(RolePermission.role_id == role.id))
        s.delete(role)
        record_tenant_event(
            s,
            tenant_id=actor.tenant_id,
            actor_id=actor.user_id,
            actor_kind=actor.kind,
            action="role.deleted",
            resource_kind="role",
            resource_id=role_id,
            outcome="ok",
            correlation_id=actor.correlation_id,
            metadata={"key": role_key},
        )
        s.flush()
        return {"deleted": True, "id": str(role_id)}
