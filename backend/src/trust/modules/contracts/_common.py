"""Shared internal helpers for the Contracts module."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.contracts.catalogue import MUTABLE_STATUSES, VENDOR_VISIBLE_STATUSES
from trust.modules.contracts.models import Contract
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.models import MembershipRole, Role
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import DomainError, Forbidden, NotFound
from trust.shared.outbox import OutboxEvent


class InvalidTransition(DomainError):
    status = 409
    code = "INVALID_TRANSITION"
    title = "Invalid state transition"


def caller_roles(s: Session, membership_id: uuid.UUID) -> set[str]:
    """Role keys directly assigned to a membership (the policy used by approval stages)."""
    return set(
        s.execute(
            select(Role.key)
            .join(MembershipRole, MembershipRole.role_id == Role.id)
            .where(MembershipRole.membership_id == membership_id)
        )
        .scalars()
        .all()
    )


def require_mutable(c: Contract, what: str) -> None:
    """Refuse to change the working draft of a contract that is frozen by its lifecycle state."""
    if c.status not in MUTABLE_STATUSES:
        raise InvalidTransition(
            f"{what} cannot be changed while the contract is {c.status}",
            code="CONTRACT_NOT_EDITABLE",
        )


def now_utc() -> datetime:
    return datetime.now(UTC)


def is_external(p: Principal) -> bool:
    return p.user_kind == "external"


def check_perm(ctx: PlatformContext, p: Principal, permission: str) -> None:
    """Authorize `permission` and record an audit denial on failure."""
    try:
        authorize(p, permission)
    except Forbidden:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="authz.denied",
                resource_kind="contract",
                resource_id=None,
                outcome="denied",
                correlation_id=p.correlation_id,
                metadata={"permission": permission},
            )
        raise


def audit_event(
    s: Session,
    p: Principal,
    action: str,
    kind: str,
    rid: uuid.UUID | None,
    meta: dict[str, Any] | None = None,
) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        action=action,
        resource_kind=kind,
        resource_id=rid,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=meta,
    )


def emit_event(
    s: Session,
    tenant_id: uuid.UUID,
    correlation_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> None:
    s.add(
        OutboxEvent(
            tenant_id=tenant_id,
            type=event_type,
            payload=payload,
            correlation_id=correlation_id,
        )
    )


def scope_contract(s: Session, p: Principal, contract_id: uuid.UUID) -> Contract:
    c = s.get(Contract, contract_id)  # RLS already confines to p.tenant_id
    if c is None:
        raise NotFound("contract not found")
    if is_external(p) and (c.vendor_id != p.vendor_id or c.status not in VENDOR_VISIBLE_STATUSES):
        raise NotFound("contract not found")
    return c


def render_template(body_template: str, variables: dict[str, str]) -> str:
    """Plain placeholder replacement (`{{key}}`); never evaluates expressions."""
    rendered = body_template
    for key, value in variables.items():
        rendered = rendered.replace(f"{{{{{key}}}}}", value)
    return rendered
