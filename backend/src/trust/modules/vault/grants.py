"""Step 17.3: Vault grant state machine, four-eyes approval, expiry, and single-admin recovery."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.vault._common import (
    DEFAULT_PAGE_LIMIT,
    InvalidTransition,
    check_perm,
    normalize_pagination,
    now_utc,
    record_vault_audit,
    require_internal_human,
)
from trust.modules.vault.models import VaultGrant, VaultItem
from trust.platform.authorization.models import MembershipRole, RolePermission
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AppUser
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, NotFound, ValidationFailed

DEFAULT_GRANT_TTL_HOURS = 24
MAX_GRANT_TTL_HOURS = 168
RECOVERY_MAX_GRANT_TTL_HOURS = 4
MIN_JUSTIFICATION_LEN = 5
MAX_JUSTIFICATION_LEN = 500
MIN_RECOVERY_JUSTIFICATION_LEN = 10


def _grant_view(g: VaultGrant, *, now: datetime | None = None) -> dict[str, Any]:
    effective_now = now or now_utc()
    effective_status = g.status
    if effective_status in ("active", "requested") and g.expires_at <= effective_now:
        effective_status = "expired"
    return {
        "id": str(g.id),
        "item_id": str(g.item_id),
        "principal_id": str(g.principal_id),
        "grant_level": g.grant_level,
        "status": effective_status,
        "justification": g.justification,
        "decision_reason": g.decision_reason,
        "requested_by": str(g.requested_by),
        "decided_by": str(g.decided_by) if g.decided_by else None,
        "decided_at": g.decided_at.isoformat() if g.decided_at else None,
        "expires_at": g.expires_at.isoformat(),
        "revoked_by": str(g.revoked_by) if g.revoked_by else None,
        "revoked_at": g.revoked_at.isoformat() if g.revoked_at else None,
        "created_at": g.created_at.isoformat(),
    }


def _validate_justification(raw: str, *, min_len: int = MIN_JUSTIFICATION_LEN) -> str:
    clean = raw.strip()
    if len(clean) < min_len or len(clean) > MAX_JUSTIFICATION_LEN:
        raise ValidationFailed(
            f"justification must be between {min_len} and {MAX_JUSTIFICATION_LEN} characters"
        )
    return clean


def _validate_ttl(ttl_hours: int, *, max_hours: int = MAX_GRANT_TTL_HOURS) -> int:
    if ttl_hours < 1 or ttl_hours > max_hours:
        raise ValidationFailed(f"ttl_hours must be between 1 and {max_hours}")
    return ttl_hours


def _require_active_item(s: Session, item_id: uuid.UUID) -> VaultItem:
    item = s.get(VaultItem, item_id)
    if item is None:
        raise NotFound("vault item not found")
    if item.status != "active":
        raise InvalidTransition(f"cannot manage grants for vault item in status '{item.status}'")
    return item


def _require_active_internal_human_user(
    s: Session, tenant_id: uuid.UUID, user_id: uuid.UUID
) -> Membership:
    member = s.execute(
        select(Membership).where(
            Membership.tenant_id == tenant_id,
            Membership.user_id == user_id,
        )
    ).scalar_one_or_none()
    user = s.get(AppUser, user_id)
    if (
        member is None
        or member.status != "active"
        or member.user_kind != "internal"
        or user is None
        or user.status != "active"
    ):
        raise Forbidden("target principal must be an active internal human member")
    return member


def request_access(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    justification: str,
    ttl_hours: int = DEFAULT_GRANT_TTL_HOURS,
) -> dict[str, Any]:
    require_internal_human(ctx, p)
    check_perm(ctx, p, "vault.item.request_access")
    clean_j = _validate_justification(justification)
    _validate_ttl(ttl_hours)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _require_active_item(s, item_id)
        _require_active_internal_human_user(s, p.tenant_id, p.user_id)
        grant = VaultGrant(
            tenant_id=p.tenant_id,
            item_id=item_id,
            principal_id=p.user_id,
            grant_level="reveal",
            status="requested",
            justification=clean_j,
            requested_by=p.user_id,
            expires_at=now_utc() + timedelta(hours=ttl_hours),
        )
        s.add(grant)
        s.flush()
        record_vault_audit(
            s,
            p,
            item_id=item_id,
            access_action="grant_requested",
            audit_action="vault.grant.requested",
            justification=clean_j,
            meta={"grant_id": str(grant.id), "ttl_hours": ttl_hours},
        )
        return _grant_view(grant)


def create_direct_grant(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    principal_id: uuid.UUID,
    justification: str,
    ttl_hours: int = DEFAULT_GRANT_TTL_HOURS,
) -> dict[str, Any]:
    require_internal_human(ctx, p)
    check_perm(ctx, p, "vault.item.grant")
    if principal_id == p.user_id:
        raise Forbidden("cannot grant vault access to yourself")
    clean_j = _validate_justification(justification)
    _validate_ttl(ttl_hours)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _require_active_item(s, item_id)
        _require_active_internal_human_user(s, p.tenant_id, principal_id)
        now = now_utc()
        grant = VaultGrant(
            tenant_id=p.tenant_id,
            item_id=item_id,
            principal_id=principal_id,
            grant_level="reveal",
            status="active",
            justification=clean_j,
            requested_by=p.user_id,
            decided_by=p.user_id,
            decided_at=now,
            expires_at=now + timedelta(hours=ttl_hours),
        )
        s.add(grant)
        s.flush()
        record_vault_audit(
            s,
            p,
            item_id=item_id,
            access_action="direct_granted",
            audit_action="vault.grant.direct_granted",
            justification=clean_j,
            meta={
                "grant_id": str(grant.id),
                "principal_id": str(principal_id),
                "ttl_hours": ttl_hours,
            },
        )
        return _grant_view(grant)


def approve_grant(
    ctx: PlatformContext,
    p: Principal,
    grant_id: uuid.UUID,
    *,
    reason: str | None = None,
) -> dict[str, Any]:
    require_internal_human(ctx, p)
    check_perm(ctx, p, "vault.item.grant")
    clean_reason = reason.strip()[:MAX_JUSTIFICATION_LEN] if reason else None

    expired_hit = False
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        grant = s.execute(
            select(VaultGrant).where(VaultGrant.id == grant_id).with_for_update()
        ).scalar_one_or_none()
        if grant is None:
            raise NotFound("vault grant not found")
        if grant.status != "requested":
            raise InvalidTransition(f"cannot approve grant in status '{grant.status}'")
        if grant.requested_by == p.user_id:
            raise Forbidden("cannot approve your own vault access request")
        _require_active_item(s, grant.item_id)
        _require_active_internal_human_user(s, p.tenant_id, grant.principal_id)

        now = now_utc()
        if grant.expires_at <= now:
            grant.status = "expired"
            record_vault_audit(
                s,
                p,
                item_id=grant.item_id,
                access_action="grant_expired",
                audit_action="vault.grant.expired",
                meta={"grant_id": str(grant.id)},
            )
            expired_hit = True
        else:
            grant.status = "active"
            grant.decided_by = p.user_id
            grant.decided_at = now
            grant.decision_reason = clean_reason
            record_vault_audit(
                s,
                p,
                item_id=grant.item_id,
                access_action="grant_approved",
                audit_action="vault.grant.approved",
                justification=clean_reason,
                meta={"grant_id": str(grant.id), "principal_id": str(grant.principal_id)},
            )
            s.flush()
            view = _grant_view(grant)

    if expired_hit:
        raise InvalidTransition("vault access request has already expired")
    return view


def deny_grant(
    ctx: PlatformContext,
    p: Principal,
    grant_id: uuid.UUID,
    *,
    reason: str,
) -> dict[str, Any]:
    require_internal_human(ctx, p)
    check_perm(ctx, p, "vault.item.grant")
    clean_reason = _validate_justification(reason)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        grant = s.execute(
            select(VaultGrant).where(VaultGrant.id == grant_id).with_for_update()
        ).scalar_one_or_none()
        if grant is None:
            raise NotFound("vault grant not found")
        if grant.status != "requested":
            raise InvalidTransition(f"cannot deny grant in status '{grant.status}'")
        grant.status = "denied"
        grant.decided_by = p.user_id
        grant.decided_at = now_utc()
        grant.decision_reason = clean_reason
        record_vault_audit(
            s,
            p,
            item_id=grant.item_id,
            access_action="grant_denied",
            audit_action="vault.grant.denied",
            justification=clean_reason,
            meta={"grant_id": str(grant.id), "principal_id": str(grant.principal_id)},
        )
        s.flush()
        return _grant_view(grant)


def revoke_grant(
    ctx: PlatformContext,
    p: Principal,
    grant_id: uuid.UUID,
    *,
    reason: str | None = None,
) -> dict[str, Any]:
    require_internal_human(ctx, p)
    check_perm(ctx, p, "vault.item.grant")
    clean_reason = reason.strip()[:MAX_JUSTIFICATION_LEN] if reason else None

    expired_hit = False
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        grant = s.execute(
            select(VaultGrant).where(VaultGrant.id == grant_id).with_for_update()
        ).scalar_one_or_none()
        if grant is None:
            raise NotFound("vault grant not found")
        if grant.status != "active":
            raise InvalidTransition(f"cannot revoke grant in status '{grant.status}'")
        now = now_utc()
        if grant.expires_at <= now:
            grant.status = "expired"
            record_vault_audit(
                s,
                p,
                item_id=grant.item_id,
                access_action="grant_expired",
                audit_action="vault.grant.expired",
                meta={"grant_id": str(grant.id)},
            )
            expired_hit = True
        else:
            grant.status = "revoked"
            grant.revoked_by = p.user_id
            grant.revoked_at = now
            if clean_reason:
                grant.decision_reason = clean_reason
            record_vault_audit(
                s,
                p,
                item_id=grant.item_id,
                access_action="grant_revoked",
                audit_action="vault.grant.revoked",
                justification=clean_reason,
                meta={"grant_id": str(grant.id), "principal_id": str(grant.principal_id)},
            )
            s.flush()
            view = _grant_view(grant, now=now)

    if expired_hit:
        raise InvalidTransition("vault grant has already expired")
    return view


def expire_grant(
    ctx: PlatformContext,
    p: Principal,
    grant_id: uuid.UUID,
) -> dict[str, Any]:
    """Idempotently transition an expired `requested`/`active` grant to `expired`."""
    require_internal_human(ctx, p)
    check_perm(ctx, p, "vault.item.grant")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        grant = s.execute(
            select(VaultGrant).where(VaultGrant.id == grant_id).with_for_update()
        ).scalar_one_or_none()
        if grant is None:
            raise NotFound("vault grant not found")
        now = now_utc()
        if grant.status == "expired":
            return _grant_view(grant, now=now)
        if grant.status not in ("active", "requested"):
            raise InvalidTransition(f"cannot expire grant in status '{grant.status}'")
        if grant.expires_at > now:
            raise InvalidTransition("vault grant has not expired yet")
        grant.status = "expired"
        record_vault_audit(
            s,
            p,
            item_id=grant.item_id,
            access_action="grant_expired",
            audit_action="vault.grant.expired",
            meta={"grant_id": str(grant.id)},
        )
        s.flush()
        return _grant_view(grant, now=now)


def list_grants(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "vault.item.read_meta")
    limit, offset = normalize_pagination(limit, offset)
    now = now_utc()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if s.get(VaultItem, item_id) is None:
            raise NotFound("vault item not found")
        stmt = (
            select(VaultGrant)
            .where(VaultGrant.item_id == item_id)
            .order_by(VaultGrant.created_at.desc(), VaultGrant.id.desc())
        )
        if "vault.item.grant" not in p.permissions:
            stmt = stmt.where(VaultGrant.principal_id == p.user_id)
        rows = s.execute(stmt.limit(limit).offset(offset)).scalars()
        return [_grant_view(g, now=now) for g in rows]


def issue_recovery_grant(
    ctx: PlatformContext,
    p: Principal,
    *,
    tenant_id: uuid.UUID,
    item_id: uuid.UUID,
    membership_id: uuid.UUID,
    justification: str,
    ttl_hours: int = RECOVERY_MAX_GRANT_TTL_HOURS,
) -> dict[str, Any]:
    """Single-admin recovery: Platform Admin issues <=4h grant to an eligible human revealer."""
    if not p.is_platform_admin or p.kind != "human":
        raise Forbidden("human platform administrator required")
    clean_j = _validate_justification(justification, min_len=MIN_RECOVERY_JUSTIFICATION_LEN)
    _validate_ttl(ttl_hours, max_hours=RECOVERY_MAX_GRANT_TTL_HOURS)

    with tenant_session(tenant_id, ctx.engine, p.user_id) as s:
        tenant = s.get(Tenant, tenant_id)
        if tenant is None or tenant.status != "active":
            raise NotFound("active tenant not found")
        member = s.get(Membership, membership_id)
        if member is None or member.status != "active" or member.user_kind != "internal":
            raise Forbidden("target membership must be an active internal member")
        user = s.get(AppUser, member.user_id)
        if user is None or user.status != "active":
            raise Forbidden("target user must be an active human user")
        has_reveal = (
            s.execute(
                select(RolePermission.permission_key)
                .join(MembershipRole, MembershipRole.role_id == RolePermission.role_id)
                .where(
                    MembershipRole.membership_id == member.id,
                    RolePermission.permission_key == "vault.item.reveal",
                )
            ).scalar_one_or_none()
            is not None
        )
        if not has_reveal:
            raise Forbidden("target member must hold vault.item.reveal permission")

        _require_active_item(s, item_id)
        now = now_utc()
        grant = VaultGrant(
            tenant_id=tenant_id,
            item_id=item_id,
            principal_id=member.user_id,
            grant_level="reveal",
            status="active",
            justification=clean_j,
            requested_by=p.user_id,
            decided_by=p.user_id,
            decided_at=now,
            expires_at=now + timedelta(hours=ttl_hours),
        )
        s.add(grant)
        s.flush()
        record_vault_audit(
            s,
            p,
            item_id=item_id,
            access_action="direct_granted",
            audit_action="vault.recovery.grant_issued",
            justification=clean_j,
            meta={
                "grant_id": str(grant.id),
                "membership_id": str(member.id),
                "principal_id": str(member.user_id),
                "ttl_hours": ttl_hours,
            },
            tenant_id=tenant_id,
        )
        from trust.platform.security_audit.service import record_security_event

        record_security_event(
            s,
            ctx,
            tenant_id=tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="vault",
            action="vault.recovery_grant.issued",
            severity="critical",
            resource_kind="vault_grant",
            resource_id=str(grant.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={
                "item_id": str(item_id),
                "principal_id": str(member.user_id),
                "ttl_hours": ttl_hours,
            },
        )
        return _grant_view(grant)
