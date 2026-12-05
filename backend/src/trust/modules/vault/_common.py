"""Shared internal helpers for the Vault module."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from trust.modules.vault.models import VaultAccessLog
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, ValidationFailed
from trust.shared.outbox import OutboxEvent

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200


class InvalidTransition(Conflict):
    status = 409
    code = "INVALID_TRANSITION"
    title = "Invalid state transition"


def now_utc() -> datetime:
    return datetime.now(UTC)


def is_external(p: Principal) -> bool:
    return p.user_kind == "external"


def normalize_pagination(
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> tuple[int, int]:
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    return limit, offset


def require_internal(ctx: PlatformContext, p: Principal) -> None:
    """Vault is strictly internal-only; external vendors are always denied."""
    if is_external(p):
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="authz.denied",
                resource_kind="vault",
                resource_id=None,
                outcome="denied",
                correlation_id=p.correlation_id,
                metadata={"reason": "external_user_forbidden"},
            )
        raise Forbidden("external users cannot access Vault")


def require_internal_human(ctx: PlatformContext, p: Principal) -> None:
    """Enforce both internal user kind and human principal."""
    require_internal(ctx, p)
    if p.kind != "human":
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="authz.denied",
                resource_kind="vault",
                resource_id=None,
                outcome="denied",
                correlation_id=p.correlation_id,
                metadata={"reason": "human_principal_required"},
            )
        raise Forbidden("this action requires a human principal")


def check_perm(ctx: PlatformContext, p: Principal, permission: str) -> None:
    """Authorize `permission` and record an audit denial on failure."""
    require_internal(ctx, p)
    try:
        authorize(p, permission)
    except Forbidden:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="authz.denied",
                resource_kind="vault",
                resource_id=None,
                outcome="denied",
                correlation_id=p.correlation_id,
                metadata={"permission": permission},
            )
        raise


def record_vault_audit(
    s: Session,
    p: Principal,
    *,
    item_id: uuid.UUID,
    access_action: str,
    audit_action: str,
    justification: str | None = None,
    meta: dict[str, Any] | None = None,
    tenant_id: uuid.UUID | None = None,
) -> None:
    """Record both an append-only `VaultAccessLog` row and a platform `AuditEvent`."""
    tid = tenant_id or p.tenant_id
    s.add(
        VaultAccessLog(
            tenant_id=tid,
            item_id=item_id,
            actor_id=p.user_id,
            action=access_action,
            justification=justification,
        )
    )
    record_tenant_event(
        s,
        tenant_id=tid,
        actor_id=p.user_id,
        action=audit_action,
        resource_kind="vault_item",
        resource_id=item_id,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=meta,
    )


def emit_vault_event(
    s: Session,
    tenant_id: uuid.UUID,
    correlation_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    """Emit metadata-only lifecycle outbox events (never secret material or reveal events)."""
    s.add(
        OutboxEvent(
            tenant_id=tenant_id,
            type=event_type,
            payload=payload,
            correlation_id=correlation_id,
        )
    )
