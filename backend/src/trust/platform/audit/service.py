"""Audit writers. They run inside the caller's transaction so an action and its audit
record commit or roll back together. Metadata must never contain secrets or tokens."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from trust.platform.audit.models import AuditEvent
from trust.platform.identity.models import PlatformAuditEvent

_FORBIDDEN_KEYS = {"password", "token", "secret", "refresh", "authorization", "id_token"}


def _clean(meta: dict[str, Any] | None) -> dict[str, Any]:
    return {k: v for k, v in (meta or {}).items() if k.lower() not in _FORBIDDEN_KEYS}


def record_tenant_event(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    action: str,
    resource_kind: str,
    resource_id: uuid.UUID | None,
    outcome: str,
    correlation_id: str,
    actor_kind: str = "human",
    metadata: dict[str, Any] | None = None,
) -> None:
    session.add(
        AuditEvent(
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_kind=actor_kind,
            action=action,
            resource_kind=resource_kind,
            resource_id=resource_id,
            outcome=outcome,
            correlation_id=correlation_id,
            event_metadata=_clean(metadata),
        )
    )


def record_platform_event(
    session: Session,
    *,
    actor_id: uuid.UUID | None,
    action: str,
    outcome: str,
    correlation_id: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    session.add(
        PlatformAuditEvent(
            actor_id=actor_id,
            action=action,
            outcome=outcome,
            correlation_id=correlation_id,
            event_metadata=_clean(metadata),
        )
    )
