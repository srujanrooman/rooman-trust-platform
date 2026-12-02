"""Request authentication: Bearer access token -> Principal.

The token only proves WHO and WHICH tenant/session. Everything that can change (session
revocation, tenant/membership status, roles, permissions) is re-read from the database on
every request inside a tenant-scoped transaction, so suspension and role changes take effect
immediately. The `X-Tenant-Id` header (or any client-supplied tenant) is never consulted.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from fastapi import Depends, Request
from sqlalchemy import select

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.models import MembershipRole, RolePermission
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AppUser, AuthSession
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, SessionInvalid, Unauthenticated


def get_ctx(request: Request) -> PlatformContext:
    ctx: PlatformContext = request.app.state.ctx
    return ctx


def correlation_id_of(request: Request) -> str:
    return str(getattr(request.state, "correlation_id", "unknown"))


def get_principal(request: Request) -> Principal:
    header = request.headers.get("Authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise Unauthenticated("bearer token required")
    ctx = get_ctx(request)
    claims = ctx.tokens.verify(token.strip())
    now = datetime.now(UTC)

    with tenant_session(claims.tenant_id, ctx.engine, claims.user_id) as s:
        sess = s.get(AuthSession, claims.session_id)
        if (
            sess is None
            or sess.revoked_at is not None
            or sess.user_id != claims.user_id
            or sess.tenant_id != claims.tenant_id
            or sess.absolute_expires_at <= now
            or sess.idle_expires_at <= now
        ):
            raise SessionInvalid("session is not active")
        user = s.get(AppUser, claims.user_id)
        tenant = s.get(Tenant, claims.tenant_id)
        member = s.execute(
            select(Membership).where(
                Membership.tenant_id == claims.tenant_id, Membership.user_id == claims.user_id
            )
        ).scalar_one_or_none()
        if user is None or user.status != "active":
            raise SessionInvalid("account is not active")
        if tenant is None or tenant.status != "active":
            raise Forbidden("organization is not active", code="TENANT_INACTIVE")
        if member is None or member.status != "active":
            raise Forbidden("membership is not active", code="MEMBERSHIP_INACTIVE")
        perms = frozenset(
            s.execute(
                select(RolePermission.permission_key)
                .join(MembershipRole, MembershipRole.role_id == RolePermission.role_id)
                .where(MembershipRole.membership_id == member.id)
            )
            .scalars()
            .all()
        )
        principal = Principal(
            user_id=user.id,
            tenant_id=tenant.id,
            session_id=sess.id,
            membership_id=member.id,
            kind="human",
            user_kind=member.user_kind,
            vendor_id=member.vendor_id,
            permissions=perms,
            is_platform_admin=user.is_platform_admin,
            correlation_id=correlation_id_of(request),
        )
    return principal


def require_permission(permission: str) -> Callable[..., Principal]:
    def dependency(request: Request, principal: Principal = Depends(get_principal)) -> Principal:
        try:
            authorize(principal, permission)
        except Forbidden:
            ctx = get_ctx(request)
            # Denials are security events: record them in their own committed transaction.
            with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as s:
                record_tenant_event(
                    s,
                    tenant_id=principal.tenant_id,
                    actor_id=principal.user_id,
                    action="authz.denied",
                    resource_kind="endpoint",
                    resource_id=None,
                    outcome="denied",
                    correlation_id=principal.correlation_id,
                    metadata={"permission": permission, "path": request.url.path},
                )
            raise
        return principal

    return dependency


def require_platform_admin(principal: Principal = Depends(get_principal)) -> Principal:
    if not principal.is_platform_admin:
        raise Forbidden("platform administrator required")
    return principal
