"""SCIM 2.0 provisioning service, bearer token management, filtering, pagination, and bulk ops."""

from __future__ import annotations

import re
import time
import uuid
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, text, update
from sqlalchemy.orm import Session

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.models import MembershipRole, Role
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.enterprise_identity.models import (
    ScimToken,
    ScimUserMapping,
    VaultGroup,
    VaultGroupMember,
)
from trust.platform.identity.models import AppUser, AuthSession
from trust.platform.identity.tokens import new_secret, sha256_hex
from trust.platform.security_audit.service import record_security_event
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session, unscoped_session
from trust.shared.errors import (
    Conflict,
    Forbidden,
    NotFound,
    RateLimited,
    Unauthenticated,
    ValidationFailed,
)

SCIM_USER_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:User"
SCIM_GROUP_SCHEMA = "urn:ietf:params:scim:schemas:core:2.0:Group"
SCIM_LIST_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:ListResponse"
SCIM_BULK_RESP_SCHEMA = "urn:ietf:params:scim:api:messages:2.0:BulkResponse"
SCIM_ALLOWED_SCOPES = frozenset({"scim.read", "scim.write"})

# Simple in-process sliding window rate limiter for SCIM tokens (120 req / 60s per token).
_RATE_BUCKETS: dict[uuid.UUID, deque[float]] = defaultdict(deque)
_RATE_LIMIT = 120
_RATE_WINDOW_SEC = 60.0


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class ScimPrincipal:
    tenant_id: uuid.UUID
    token_id: uuid.UUID
    actor_id: uuid.UUID
    scopes: frozenset[str]
    correlation_id: str


def create_scim_token(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    scopes: list[str] | None = None,
    expires_in_days: int | None = 90,
) -> dict[str, Any]:
    authorize(p, "user.manage")
    cleaned_name = name.strip()
    if len(cleaned_name) < 2:
        raise ValidationFailed("token name must be at least 2 characters")
    requested_scopes = sorted(set(scopes or ["scim.read", "scim.write"]))
    invalid = set(requested_scopes) - SCIM_ALLOWED_SCOPES
    if invalid:
        raise ValidationFailed(f"invalid SCIM scope(s): {', '.join(sorted(invalid))}")
    raw_token = f"scim_{new_secret()}"
    prefix = raw_token[:12]
    token_hash = sha256_hex(raw_token)
    expires_at = (
        _now() + timedelta(days=expires_in_days) if expires_in_days is not None else None
    )
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = ScimToken(
            tenant_id=p.tenant_id,
            name=cleaned_name,
            token_prefix=prefix,
            token_hash=token_hash,
            scopes=requested_scopes,
            created_by=p.user_id,
            expires_at=expires_at,
        )
        s.add(row)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="scim.token.created",
            resource_kind="scim_token",
            resource_id=str(row.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"name": row.name, "scopes": requested_scopes},
        )
        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="scim",
            action="scim.token.created",
            severity="medium",
            resource_kind="scim_token",
            resource_id=str(row.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"name": row.name, "scopes": requested_scopes},
        )
        out = row.to_dict()
        out["token"] = raw_token
        return out


def list_scim_tokens(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "user.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(select(ScimToken).order_by(ScimToken.created_at.desc())).all()
        return {"items": [r.to_dict() for r in rows]}


def rotate_scim_token(
    ctx: PlatformContext,
    p: Principal,
    token_id: uuid.UUID,
) -> dict[str, Any]:
    authorize(p, "user.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        old = s.get(ScimToken, token_id)
        if old is None:
            raise NotFound("SCIM token not found")
        now = _now()
        old.revoked_at = now
        raw_token = f"scim_{new_secret()}"
        new_row = ScimToken(
            tenant_id=p.tenant_id,
            name=old.name,
            token_prefix=raw_token[:12],
            token_hash=sha256_hex(raw_token),
            scopes=list(old.scopes),
            created_by=p.user_id,
            expires_at=old.expires_at,
        )
        s.add(new_row)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="scim.token.rotated",
            resource_kind="scim_token",
            resource_id=str(new_row.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"replaced_token_id": str(old.id)},
        )
        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="scim",
            action="scim.token.rotated",
            severity="medium",
            resource_kind="scim_token",
            resource_id=str(new_row.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"replaced_token_id": str(old.id)},
        )
        out = new_row.to_dict()
        out["token"] = raw_token
        return out


def revoke_scim_token(
    ctx: PlatformContext,
    p: Principal,
    token_id: uuid.UUID,
) -> dict[str, Any]:
    authorize(p, "user.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = s.get(ScimToken, token_id)
        if row is None:
            raise NotFound("SCIM token not found")
        if row.revoked_at is None:
            row.revoked_at = _now()
            s.flush()
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                actor_kind=p.kind,
                action="scim.token.revoked",
                resource_kind="scim_token",
                resource_id=str(row.id),
                outcome="ok",
                correlation_id=p.correlation_id,
            )
            record_security_event(
                s,
                ctx,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                actor_kind=p.kind,
                category="scim",
                action="scim.token.revoked",
                severity="medium",
                resource_kind="scim_token",
                resource_id=str(row.id),
                outcome="ok",
                correlation_id=p.correlation_id,
            )
        return {"id": str(row.id), "revoked": True}


def authenticate_scim_token(
    ctx: PlatformContext,
    raw_token: str,
    required_scope: str,
    correlation_id: str,
) -> ScimPrincipal:
    token_hash = sha256_hex(raw_token.strip())
    now = _now()
    with unscoped_session(ctx.engine) as s:
        s.execute(text("SELECT set_config('app.scim_token_hash', :h, true)"), {"h": token_hash})
        row = s.scalar(select(ScimToken).where(ScimToken.token_hash == token_hash))
        if row is None or row.revoked_at is not None:
            raise Unauthenticated("invalid or revoked SCIM token")
        if row.expires_at is not None and row.expires_at <= now:
            raise Unauthenticated("SCIM token expired")
        scopes = frozenset(row.scopes or [])
        if required_scope not in scopes:
            raise Forbidden(f"SCIM token lacks required scope '{required_scope}'")

        # Per-token sliding window rate limit
        mono = time.monotonic()
        bucket = _RATE_BUCKETS[row.id]
        while bucket and mono - bucket[0] > _RATE_WINDOW_SEC:
            bucket.popleft()
        if len(bucket) >= _RATE_LIMIT:
            raise RateLimited("SCIM token rate limit exceeded")
        bucket.append(mono)

        sp = ScimPrincipal(
            tenant_id=row.tenant_id,
            token_id=row.id,
            actor_id=row.created_by,
            scopes=scopes,
            correlation_id=correlation_id,
        )

    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as ts:
        ts.execute(
            update(ScimToken).where(ScimToken.id == sp.token_id).values(last_used_at=now)
        )
    return sp


def list_provisioned_users(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "user.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.execute(
            select(ScimUserMapping, AppUser, Membership)
            .join(AppUser, AppUser.id == ScimUserMapping.user_id)
            .join(
                Membership,
                (Membership.user_id == AppUser.id)
                & (Membership.tenant_id == ScimUserMapping.tenant_id),
            )
            .order_by(ScimUserMapping.updated_at.desc())
        ).all()
        return {
            "items": [
                {
                    "id": str(m.user_id),
                    "external_id": m.external_id,
                    "user_name": m.user_name,
                    "display_name": u.display_name,
                    "active": m.active and mem.status == "active",
                    "membership_status": mem.status,
                    "updated_at": m.updated_at.isoformat(),
                }
                for m, u, mem in rows
            ]
        }


# ------------------------------------------------------------------ SCIM Discovery


def scim_service_provider_config() -> dict[str, Any]:
    return {
        "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ServiceProviderConfig"],
        "patch": {"supported": True},
        "bulk": {"supported": True, "maxOperations": 100, "maxPayloadSize": 1048576},
        "filter": {"supported": True, "maxResults": 200},
        "changePassword": {"supported": False},
        "sort": {"supported": False},
        "etag": {"supported": False},
        "authenticationSchemes": [
            {
                "type": "oauthbearertoken",
                "name": "OAuth Bearer Token",
                "description": "Tenant-scoped SCIM 2.0 Bearer provisioning token.",
                "primary": True,
            }
        ],
    }


def scim_schemas() -> dict[str, Any]:
    return {
        "schemas": [SCIM_LIST_SCHEMA],
        "totalResults": 2,
        "Resources": [
            {"id": SCIM_USER_SCHEMA, "name": "User", "endpoint": "/Users"},
            {"id": SCIM_GROUP_SCHEMA, "name": "Group", "endpoint": "/Groups"},
        ],
    }


def scim_resource_types() -> dict[str, Any]:
    return {
        "schemas": [SCIM_LIST_SCHEMA],
        "totalResults": 2,
        "Resources": [
            {
                "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"],
                "id": "User",
                "name": "User",
                "endpoint": "/Users",
                "schema": SCIM_USER_SCHEMA,
            },
            {
                "schemas": ["urn:ietf:params:scim:schemas:core:2.0:ResourceType"],
                "id": "Group",
                "name": "Group",
                "endpoint": "/Groups",
                "schema": SCIM_GROUP_SCHEMA,
            },
        ],
    }


# ------------------------------------------------------------------ SCIM Users


def _user_resource(
    u: AppUser,
    mem: Membership,
    mapping: ScimUserMapping | None,
) -> dict[str, Any]:
    active = mem.status == "active" and u.status == "active"
    return {
        "schemas": [SCIM_USER_SCHEMA],
        "id": str(u.id),
        "externalId": mapping.external_id if mapping else None,
        "userName": mapping.user_name if mapping else u.email,
        "displayName": u.display_name,
        "active": active,
        "emails": [{"value": u.email, "primary": True, "type": "work"}],
        "meta": {
            "resourceType": "User",
            "created": u.created_at.isoformat(),
            "lastModified": (mapping.updated_at if mapping else u.updated_at).isoformat(),
        },
    }


def _extract_email(payload: dict[str, Any]) -> str:
    emails = payload.get("emails") or []
    if isinstance(emails, list):
        for entry in emails:
            if isinstance(entry, dict) and entry.get("value"):
                return str(entry["value"]).strip().lower()
    uname = str(payload.get("userName") or "").strip().lower()
    if "@" in uname:
        return uname
    raise ValidationFailed("SCIM user requires a valid email in userName or emails[0].value")


def _extract_display_name(payload: dict[str, Any], email: str) -> str:
    if payload.get("displayName"):
        return str(payload["displayName"]).strip()[:200]
    name_obj = payload.get("name")
    if isinstance(name_obj, dict):
        if name_obj.get("formatted"):
            return str(name_obj["formatted"]).strip()[:200]
        parts = [str(name_obj.get("givenName") or ""), str(name_obj.get("familyName") or "")]
        joined = " ".join(x for x in parts if x).strip()
        if joined:
            return joined[:200]
    return email.split("@", 1)[0][:200]


def _apply_scim_filter(
    rows: list[tuple[AppUser, Membership, ScimUserMapping | None]],
    filter_expr: str | None,
) -> list[tuple[AppUser, Membership, ScimUserMapping | None]]:
    if not filter_expr or not filter_expr.strip():
        return rows
    m = re.match(
        r'^\s*(userName|externalId|active)\s+eq\s+(?:"([^"]*)"|(true|false))\s*$',
        filter_expr,
        re.IGNORECASE,
    )
    if not m:
        raise ValidationFailed("unsupported SCIM filter syntax; supported: userName/externalId/active eq ...")
    attr = m.group(1).lower()
    val = m.group(2) if m.group(2) is not None else m.group(3)
    out = []
    for u, mem, mp in rows:
        res = _user_resource(u, mem, mp)
        if (
            (attr == "username" and str(res["userName"]).lower() == str(val).lower())
            or (attr == "externalid" and str(res.get("externalId") or "") == str(val))
            or (attr == "active" and str(res["active"]).lower() == str(val).lower())
        ):
            out.append((u, mem, mp))
    return out


def scim_list_users(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    *,
    filter_expr: str | None = None,
    start_index: int = 1,
    count: int = 50,
) -> dict[str, Any]:
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        rows = s.execute(
            select(AppUser, Membership, ScimUserMapping)
            .join(Membership, Membership.user_id == AppUser.id)
            .outerjoin(
                ScimUserMapping,
                (ScimUserMapping.user_id == AppUser.id)
                & (ScimUserMapping.tenant_id == sp.tenant_id),
            )
            .where(Membership.tenant_id == sp.tenant_id)
            .order_by(AppUser.email.asc())
        ).all()
        filtered = _apply_scim_filter(rows, filter_expr)
        total = len(filtered)
        start = max(0, start_index - 1)
        page = filtered[start : start + max(1, min(count, 200))]
        return {
            "schemas": [SCIM_LIST_SCHEMA],
            "totalResults": total,
            "startIndex": start_index,
            "itemsPerPage": len(page),
            "Resources": [_user_resource(u, mem, mp) for u, mem, mp in page],
        }


def scim_create_user(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    payload: dict[str, Any],
) -> dict[str, Any]:
    email = _extract_email(payload)
    display_name = _extract_display_name(payload, email)
    external_id = str(payload.get("externalId") or email).strip()[:255]
    user_name = str(payload.get("userName") or email).strip()[:320]
    active = bool(payload.get("active", True))

    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        existing_map = s.scalar(
            select(ScimUserMapping).where(ScimUserMapping.external_id == external_id)
        )
        if existing_map is not None:
            raise Conflict("SCIM user with this externalId already exists in tenant")

        u = s.scalar(select(AppUser).where(AppUser.email == email))
        if u is None:
            u = AppUser(
                email=email,
                display_name=display_name,
                password_hash=None,
                status="active",
                email_verified=True,
            )
            s.add(u)
            s.flush()

        mem = s.scalar(
            select(Membership).where(
                Membership.tenant_id == sp.tenant_id, Membership.user_id == u.id
            )
        )
        if mem is not None:
            raise Conflict("user is already a member of this tenant")

        mem = Membership(
            tenant_id=sp.tenant_id,
            user_id=u.id,
            status="active" if active else "suspended",
            user_kind="internal",
        )
        s.add(mem)
        s.flush()

        # Assign least-privilege employee role only (never admin/revealer)
        emp_role = s.scalar(
            select(Role).where(Role.tenant_id.is_(None), Role.key == "employee")
        )
        if emp_role is not None:
            s.add(
                MembershipRole(
                    membership_id=mem.id,
                    role_id=emp_role.id,
                    tenant_id=sp.tenant_id,
                )
            )

        mp = ScimUserMapping(
            tenant_id=sp.tenant_id,
            user_id=u.id,
            external_id=external_id,
            user_name=user_name,
            active=active,
            meta_json={"provisioned_by_token": str(sp.token_id)},
        )
        s.add(mp)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=sp.tenant_id,
            actor_id=sp.actor_id,
            actor_kind="service",
            action="scim.user.provisioned",
            resource_kind="user",
            resource_id=str(u.id),
            outcome="ok",
            correlation_id=sp.correlation_id,
            metadata={"external_id": external_id, "active": active},
        )
        return _user_resource(u, mem, mp)


def scim_get_user(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    user_id: uuid.UUID,
) -> dict[str, Any]:
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        row = s.execute(
            select(AppUser, Membership, ScimUserMapping)
            .join(Membership, Membership.user_id == AppUser.id)
            .outerjoin(
                ScimUserMapping,
                (ScimUserMapping.user_id == AppUser.id)
                & (ScimUserMapping.tenant_id == sp.tenant_id),
            )
            .where(AppUser.id == user_id, Membership.tenant_id == sp.tenant_id)
        ).one_or_none()
        if row is None:
            raise NotFound("SCIM user not found")
        return _user_resource(*row)


def _suspend_or_reactivate_member(
    s: Session,
    tenant_id: uuid.UUID,
    u: AppUser,
    mem: Membership,
    mp: ScimUserMapping | None,
    *,
    active: bool,
    actor_id: uuid.UUID,
    correlation_id: str,
) -> None:
    now = _now()
    mem.status = "active" if active else "suspended"
    mem.updated_at = now
    if mp is not None:
        mp.active = active
        mp.updated_at = now
    if not active:
        s.execute(
            update(AuthSession)
            .where(
                AuthSession.tenant_id == tenant_id,
                AuthSession.user_id == u.id,
                AuthSession.revoked_at.is_(None),
            )
            .values(revoked_at=now, revoked_reason="scim_deprovisioned")
        )
    record_tenant_event(
        s,
        tenant_id=tenant_id,
        actor_id=actor_id,
        actor_kind="service",
        action="scim.user.reactivated" if active else "scim.user.suspended",
        resource_kind="user",
        resource_id=str(u.id),
        outcome="ok",
        correlation_id=correlation_id,
        metadata={"active": active},
    )


def scim_replace_user(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    user_id: uuid.UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        row = s.execute(
            select(AppUser, Membership, ScimUserMapping)
            .join(Membership, Membership.user_id == AppUser.id)
            .outerjoin(
                ScimUserMapping,
                (ScimUserMapping.user_id == AppUser.id)
                & (ScimUserMapping.tenant_id == sp.tenant_id),
            )
            .where(AppUser.id == user_id, Membership.tenant_id == sp.tenant_id)
        ).one_or_none()
        if row is None:
            raise NotFound("SCIM user not found")
        u, mem, mp = row
        if "displayName" in payload or "name" in payload:
            u.display_name = _extract_display_name(payload, u.email)
            u.updated_at = _now()
        if "active" in payload:
            _suspend_or_reactivate_member(
                s,
                sp.tenant_id,
                u,
                mem,
                mp,
                active=bool(payload["active"]),
                actor_id=sp.actor_id,
                correlation_id=sp.correlation_id,
            )
        s.flush()
        return _user_resource(u, mem, mp)


def scim_patch_user(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    user_id: uuid.UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    ops = payload.get("Operations") or []
    if not isinstance(ops, list):
        raise ValidationFailed("Operations must be a list")
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        row = s.execute(
            select(AppUser, Membership, ScimUserMapping)
            .join(Membership, Membership.user_id == AppUser.id)
            .outerjoin(
                ScimUserMapping,
                (ScimUserMapping.user_id == AppUser.id)
                & (ScimUserMapping.tenant_id == sp.tenant_id),
            )
            .where(AppUser.id == user_id, Membership.tenant_id == sp.tenant_id)
        ).one_or_none()
        if row is None:
            raise NotFound("SCIM user not found")
        u, mem, mp = row
        for op in ops:
            if not isinstance(op, dict):
                continue
            path = str(op.get("path") or "").lower()
            val = op.get("value")
            if path == "active" or (not path and isinstance(val, dict) and "active" in val):
                target_active = val["active"] if isinstance(val, dict) else val
                _suspend_or_reactivate_member(
                    s,
                    sp.tenant_id,
                    u,
                    mem,
                    mp,
                    active=bool(target_active),
                    actor_id=sp.actor_id,
                    correlation_id=sp.correlation_id,
                )
            if path == "displayname" or (not path and isinstance(val, dict) and "displayName" in val):
                dn = val["displayName"] if isinstance(val, dict) else val
                if dn:
                    u.display_name = str(dn).strip()[:200]
                    u.updated_at = _now()
        s.flush()
        return _user_resource(u, mem, mp)


def scim_delete_user(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    user_id: uuid.UUID,
) -> None:
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        row = s.execute(
            select(AppUser, Membership, ScimUserMapping)
            .join(Membership, Membership.user_id == AppUser.id)
            .outerjoin(
                ScimUserMapping,
                (ScimUserMapping.user_id == AppUser.id)
                & (ScimUserMapping.tenant_id == sp.tenant_id),
            )
            .where(AppUser.id == user_id, Membership.tenant_id == sp.tenant_id)
        ).one_or_none()
        if row is None:
            raise NotFound("SCIM user not found")
        u, mem, mp = row
        _suspend_or_reactivate_member(
            s,
            sp.tenant_id,
            u,
            mem,
            mp,
            active=False,
            actor_id=sp.actor_id,
            correlation_id=sp.correlation_id,
        )
        # Remove from tenant Vault groups on deprovisioning while preserving audit history
        s.execute(
            delete(VaultGroupMember).where(VaultGroupMember.membership_id == mem.id)
        )
        s.flush()


# ------------------------------------------------------------------ SCIM Groups


def _group_resource(s: Session, g: VaultGroup) -> dict[str, Any]:
    members = s.execute(
        select(Membership.user_id, AppUser.display_name)
        .join(VaultGroupMember, VaultGroupMember.membership_id == Membership.id)
        .join(AppUser, AppUser.id == Membership.user_id)
        .where(VaultGroupMember.group_id == g.id)
    ).all()
    return {
        "schemas": [SCIM_GROUP_SCHEMA],
        "id": str(g.id),
        "externalId": g.external_id,
        "displayName": g.name,
        "members": [
            {"value": str(uid), "display": dname, "type": "User"} for uid, dname in members
        ],
        "meta": {
            "resourceType": "Group",
            "created": g.created_at.isoformat(),
            "lastModified": g.updated_at.isoformat(),
        },
    }


def _sync_scim_group_members(
    s: Session,
    tenant_id: uuid.UUID,
    group_id: uuid.UUID,
    member_entries: list[dict[str, Any]],
    *,
    replace: bool,
) -> None:
    if replace:
        s.execute(delete(VaultGroupMember).where(VaultGroupMember.group_id == group_id))
    for entry in member_entries:
        if not isinstance(entry, dict) or not entry.get("value"):
            continue
        uid = uuid.UUID(str(entry["value"]))
        mem = s.scalar(
            select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == uid)
        )
        if mem is None:
            raise NotFound(f"member user {uid} not found in tenant")
        existing = s.scalar(
            select(VaultGroupMember).where(
                VaultGroupMember.group_id == group_id,
                VaultGroupMember.membership_id == mem.id,
            )
        )
        if existing is None:
            s.add(
                VaultGroupMember(
                    tenant_id=tenant_id,
                    group_id=group_id,
                    membership_id=mem.id,
                )
            )


def scim_list_groups(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    *,
    filter_expr: str | None = None,
    start_index: int = 1,
    count: int = 50,
) -> dict[str, Any]:
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        groups = s.scalars(select(VaultGroup).order_by(VaultGroup.name.asc())).all()
        if filter_expr and filter_expr.strip():
            m = re.match(
                r'^\s*(displayName|externalId)\s+eq\s+"([^"]*)"\s*$',
                filter_expr,
                re.IGNORECASE,
            )
            if not m:
                raise ValidationFailed("unsupported SCIM group filter")
            attr, val = m.group(1).lower(), m.group(2)
            groups = [
                g
                for g in groups
                if (attr == "displayname" and g.name.lower() == val.lower())
                or (attr == "externalid" and (g.external_id or "") == val)
            ]
        total = len(groups)
        start = max(0, start_index - 1)
        page = groups[start : start + max(1, min(count, 200))]
        return {
            "schemas": [SCIM_LIST_SCHEMA],
            "totalResults": total,
            "startIndex": start_index,
            "itemsPerPage": len(page),
            "Resources": [_group_resource(s, g) for g in page],
        }


def scim_create_group(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    payload: dict[str, Any],
) -> dict[str, Any]:
    name = str(payload.get("displayName") or "").strip()[:120]
    if len(name) < 2:
        raise ValidationFailed("SCIM Group requires displayName")
    external_id = str(payload.get("externalId") or "").strip()[:255] or None
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        if s.scalar(select(VaultGroup).where(VaultGroup.name == name)) is not None:
            raise Conflict("group with displayName already exists")
        g = VaultGroup(
            tenant_id=sp.tenant_id,
            name=name,
            external_id=external_id,
            source="scim",
            role_keys=[],
            created_by=sp.actor_id,
        )
        s.add(g)
        s.flush()
        members = payload.get("members") or []
        if isinstance(members, list) and members:
            _sync_scim_group_members(s, sp.tenant_id, g.id, members, replace=True)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=sp.tenant_id,
            actor_id=sp.actor_id,
            actor_kind="service",
            action="scim.group.created",
            resource_kind="vault_group",
            resource_id=str(g.id),
            outcome="ok",
            correlation_id=sp.correlation_id,
            metadata={"name": g.name},
        )
        return _group_resource(s, g)


def scim_get_group(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    group_id: uuid.UUID,
) -> dict[str, Any]:
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("SCIM group not found")
        return _group_resource(s, g)


def scim_replace_group(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    group_id: uuid.UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("SCIM group not found")
        if payload.get("displayName"):
            g.name = str(payload["displayName"]).strip()[:120]
        if "members" in payload and isinstance(payload["members"], list):
            _sync_scim_group_members(s, sp.tenant_id, g.id, payload["members"], replace=True)
        g.updated_at = _now()
        s.flush()
        return _group_resource(s, g)


def scim_patch_group(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    group_id: uuid.UUID,
    payload: dict[str, Any],
) -> dict[str, Any]:
    ops = payload.get("Operations") or []
    if not isinstance(ops, list):
        raise ValidationFailed("Operations must be a list")
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("SCIM group not found")
        for op in ops:
            if not isinstance(op, dict):
                continue
            action = str(op.get("op") or "replace").lower()
            path = str(op.get("path") or "").lower()
            val = op.get("value")
            if path == "displayname" and val:
                g.name = str(val).strip()[:120]
            elif path == "members" or (not path and isinstance(val, dict) and "members" in val):
                entries = val["members"] if isinstance(val, dict) else val
                if action == "remove" and isinstance(entries, list):
                    for e in entries:
                        if isinstance(e, dict) and e.get("value"):
                            uid = uuid.UUID(str(e["value"]))
                            mem = s.scalar(
                                select(Membership).where(
                                    Membership.tenant_id == sp.tenant_id,
                                    Membership.user_id == uid,
                                )
                            )
                            if mem is not None:
                                s.execute(
                                    delete(VaultGroupMember).where(
                                        VaultGroupMember.group_id == g.id,
                                        VaultGroupMember.membership_id == mem.id,
                                    )
                                )
                elif isinstance(entries, list):
                    _sync_scim_group_members(
                        s,
                        sp.tenant_id,
                        g.id,
                        entries,
                        replace=(action == "replace"),
                    )
        g.updated_at = _now()
        s.flush()
        return _group_resource(s, g)


def scim_delete_group(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    group_id: uuid.UUID,
) -> None:
    with tenant_session(sp.tenant_id, ctx.engine, sp.actor_id) as s:
        g = s.get(VaultGroup, group_id)
        if g is None:
            raise NotFound("SCIM group not found")
        s.execute(delete(VaultGroup).where(VaultGroup.id == group_id))
        record_tenant_event(
            s,
            tenant_id=sp.tenant_id,
            actor_id=sp.actor_id,
            actor_kind="service",
            action="scim.group.deleted",
            resource_kind="vault_group",
            resource_id=str(group_id),
            outcome="ok",
            correlation_id=sp.correlation_id,
        )


# ------------------------------------------------------------------ SCIM Bulk


def scim_bulk(
    ctx: PlatformContext,
    sp: ScimPrincipal,
    payload: dict[str, Any],
) -> dict[str, Any]:
    ops = payload.get("Operations") or []
    if not isinstance(ops, list) or len(ops) > 100:
        raise ValidationFailed("Bulk Operations must be a list of at most 100 items")
    fail_on_errors = int(payload.get("failOnErrors") or 0)
    errors = 0
    results: list[dict[str, Any]] = []

    for op in ops:
        method = str(op.get("method") or "").upper()
        path = str(op.get("path") or "").strip()
        bulk_id = op.get("bulkId")
        data = op.get("data") or {}
        item_res: dict[str, Any] = {"method": method, "bulkId": bulk_id}
        try:
            if path == "/Users" and method == "POST":
                created = scim_create_user(ctx, sp, data)
                item_res["status"] = "201"
                item_res["location"] = f"/api/v1/scim/v2/Users/{created['id']}"
            elif path.startswith("/Users/") and method == "PATCH":
                uid = uuid.UUID(path.split("/Users/", 1)[1])
                scim_patch_user(ctx, sp, uid, data)
                item_res["status"] = "200"
            elif path.startswith("/Users/") and method == "DELETE":
                uid = uuid.UUID(path.split("/Users/", 1)[1])
                scim_delete_user(ctx, sp, uid)
                item_res["status"] = "204"
            elif path == "/Groups" and method == "POST":
                created = scim_create_group(ctx, sp, data)
                item_res["status"] = "201"
                item_res["location"] = f"/api/v1/scim/v2/Groups/{created['id']}"
            elif path.startswith("/Groups/") and method == "PATCH":
                gid = uuid.UUID(path.split("/Groups/", 1)[1])
                scim_patch_group(ctx, sp, gid, data)
                item_res["status"] = "200"
            elif path.startswith("/Groups/") and method == "DELETE":
                gid = uuid.UUID(path.split("/Groups/", 1)[1])
                scim_delete_group(ctx, sp, gid)
                item_res["status"] = "204"
            else:
                raise ValidationFailed(f"unsupported bulk operation {method} {path}")
        except Exception as exc:  # noqa: BLE001
            errors += 1
            status_code = str(getattr(exc, "status", 400))
            item_res["status"] = status_code
            item_res["response"] = {"detail": str(exc)}
            results.append(item_res)
            if fail_on_errors and errors >= fail_on_errors:
                break
            continue
        results.append(item_res)

    return {"schemas": [SCIM_BULK_RESP_SCHEMA], "Operations": results}
