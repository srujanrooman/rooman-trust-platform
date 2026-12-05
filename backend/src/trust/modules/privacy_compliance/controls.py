"""Compliance Controls management service (Step 19 Checkpoint 4.7)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from trust.modules.privacy_compliance.events import emit_privacy_event
from trust.modules.privacy_compliance.models import ComplianceControl
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200

VALID_CONTROL_STATUSES: frozenset[str] = frozenset(
    {"not_started", "in_progress", "implemented", "needs_review"}
)

_UNSET = object()


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _check_perm(ctx: PlatformContext, principal: Principal, permission: str) -> None:
    if principal.user_kind == "external":
        raise Forbidden("External users cannot access privacy compliance resources")
    try:
        authorize(principal, permission)
    except Forbidden:
        with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=principal.tenant_id,
                actor_id=principal.user_id,
                actor_kind=principal.kind,
                action="authz.denied",
                resource_kind="compliance_control",
                resource_id=None,
                outcome="denied",
                correlation_id=principal.correlation_id,
                metadata={"permission": permission},
            )
        raise


def _require_non_empty(value: Any, field_name: str, *, max_len: int | None = None) -> str:
    if not isinstance(value, str):
        raise ValidationFailed(f"{field_name} must be a non-empty string")
    trimmed = value.strip()
    if not trimmed:
        raise ValidationFailed(f"{field_name} cannot be blank")
    if max_len is not None and len(trimmed) > max_len:
        raise ValidationFailed(f"{field_name} exceeds maximum length of {max_len}")
    return trimmed


def validate_control_fields(
    *,
    control_code: str,
    framework: str,
    title: str,
    description: str,
    owner_user_id: uuid.UUID | None = None,
    status: str = "not_started",
) -> dict[str, Any]:
    clean_code = _require_non_empty(control_code, "control_code", max_len=80)
    clean_framework = _require_non_empty(framework, "framework", max_len=80)
    clean_title = _require_non_empty(title, "title", max_len=200)
    clean_description = _require_non_empty(description, "description")
    if status not in VALID_CONTROL_STATUSES:
        raise ValidationFailed(f"Unsupported control status: {status}")
    if owner_user_id is not None and not isinstance(owner_user_id, uuid.UUID):
        raise ValidationFailed("owner_user_id must be a valid UUID")
    return {
        "control_code": clean_code,
        "framework": clean_framework,
        "title": clean_title,
        "description": clean_description,
        "owner_user_id": owner_user_id,
        "status": status,
    }


def _control_view(row: ComplianceControl) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "control_code": row.control_code,
        "framework": row.framework,
        "title": row.title,
        "description": row.description,
        "owner_user_id": str(row.owner_user_id) if row.owner_user_id else None,
        "status": row.status,
        "created_by": str(row.created_by),
        "created_at": row.created_at.isoformat(),
        "updated_at": row.updated_at.isoformat(),
    }


def create_control(
    ctx: PlatformContext,
    principal: Principal,
    *,
    control_code: str,
    framework: str,
    title: str,
    description: str,
    owner_user_id: uuid.UUID | None = None,
    status: str = "not_started",
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.evidence.manage")
    cleaned = validate_control_fields(
        control_code=control_code,
        framework=framework,
        title=title,
        description=description,
        owner_user_id=owner_user_id,
        status=status,
    )

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        existing = session.execute(
            select(ComplianceControl.id).where(
                ComplianceControl.tenant_id == principal.tenant_id,
                ComplianceControl.control_code == cleaned["control_code"],
            )
        ).scalar_one_or_none()
        if existing is not None:
            raise Conflict(f"Control code '{cleaned['control_code']}' already exists")

        control = ComplianceControl(
            tenant_id=principal.tenant_id,
            created_by=principal.user_id,
            created_at=now,
            updated_at=now,
            **cleaned,
        )
        session.add(control)
        try:
            session.flush()
        except IntegrityError as exc:
            raise Conflict(f"Control code '{cleaned['control_code']}' already exists") from exc

        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.control.create",
            resource_kind="compliance_control",
            resource_id=control.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "status": control.status,
                "framework": control.framework,
            },
        )
        return _control_view(control)


def update_control(
    ctx: PlatformContext,
    principal: Principal,
    *,
    control_id: uuid.UUID,
    framework: Any = _UNSET,
    title: Any = _UNSET,
    description: Any = _UNSET,
    owner_user_id: Any = _UNSET,
    status: Any = _UNSET,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.evidence.manage")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        control = session.execute(
            select(ComplianceControl)
            .where(
                ComplianceControl.tenant_id == principal.tenant_id,
                ComplianceControl.id == control_id,
            )
            .with_for_update()
        ).scalar_one_or_none()
        if control is None:
            raise NotFound("Compliance control not found")

        from_status = control.status
        if framework is not _UNSET:
            control.framework = _require_non_empty(framework, "framework", max_len=80)
        if title is not _UNSET:
            control.title = _require_non_empty(title, "title", max_len=200)
        if description is not _UNSET:
            control.description = _require_non_empty(description, "description")
        if owner_user_id is not _UNSET:
            if owner_user_id is not None and not isinstance(owner_user_id, uuid.UUID):
                raise ValidationFailed("owner_user_id must be a valid UUID")
            control.owner_user_id = owner_user_id
        if status is not _UNSET:
            if status not in VALID_CONTROL_STATUSES:
                raise ValidationFailed(f"Unsupported control status: {status}")
            control.status = status

        control.updated_at = _now_utc()

        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="privacy.control.update",
            resource_kind="compliance_control",
            resource_id=control.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "from_status": from_status,
                "to_status": control.status,
                "framework": control.framework,
            },
        )
        return _control_view(control)


def get_control(
    ctx: PlatformContext,
    principal: Principal,
    *,
    control_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.read")
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        control = session.execute(
            select(ComplianceControl).where(
                ComplianceControl.tenant_id == principal.tenant_id,
                ComplianceControl.id == control_id,
            )
        ).scalar_one_or_none()
        if control is None:
            raise NotFound("Compliance control not found")
        return _control_view(control)


def list_controls(
    ctx: PlatformContext,
    principal: Principal,
    *,
    framework: str | None = None,
    status: str | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_perm(ctx, principal, "privacy.read")
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    if status is not None and status not in VALID_CONTROL_STATUSES:
        raise ValidationFailed(f"Unsupported control status filter: {status}")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        stmt = select(ComplianceControl).where(ComplianceControl.tenant_id == principal.tenant_id)
        if framework is not None and framework.strip():
            stmt = stmt.where(ComplianceControl.framework == framework.strip())
        if status is not None:
            stmt = stmt.where(ComplianceControl.status == status)
        rows = list(
            session.execute(
                stmt.order_by(
                    ComplianceControl.framework.asc(),
                    ComplianceControl.control_code.asc(),
                    ComplianceControl.id.asc(),
                )
                .limit(limit)
                .offset(offset)
            ).scalars()
        )
        return [_control_view(row) for row in rows]
