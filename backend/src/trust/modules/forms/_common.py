"""Shared internal helpers for the Forms module."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from trust.modules.forms.catalogue import EXTERNAL_AUDIENCES
from trust.modules.forms.models import Form
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.outbox import OutboxEvent

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200


def normalize_pagination(
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> tuple[int, int]:
    """Validate and return `(limit, offset)` bounds for list queries."""
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    return limit, offset


class InvalidTransition(Conflict):
    status = 409
    code = "INVALID_TRANSITION"
    title = "Invalid state transition"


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
                resource_kind="form",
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


def scope_form(s: Session, p: Principal, form_id: uuid.UUID) -> Form:
    """Load `Form` under RLS; external vendors only see published external/both forms."""
    f = s.get(Form, form_id)
    if f is None:
        raise NotFound("form not found")
    if is_external(p) and (f.status != "published" or f.audience not in EXTERNAL_AUDIENCES):
        raise NotFound("form not found")
    return f
