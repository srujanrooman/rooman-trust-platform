"""Retention rule management service (Step 19 Checkpoint 4.5)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.errors import RetentionRuleEffectiveWindowConflict
from trust.modules.privacy_compliance.events import (
    RETENTION_RULE_ACTIVATED,
    emit_privacy_event,
    retention_rule_activated_payload,
)
from trust.modules.privacy_compliance.holds import acquire_privacy_advisory_lock
from trust.modules.privacy_compliance.models import DeletionAssessment, RetentionRule
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200

VALID_ACTIONS: frozenset[str] = frozenset({"archive", "anonymize", "delete"})
VALID_STATUSES: frozenset[str] = frozenset({"draft", "active", "superseded", "retired"})
ALLOWED_ANCHOR_EVENTS: dict[str, frozenset[str]] = {
    "vendors": frozenset({"vendor_decided", "vendor_offboarded"}),
    "contracts": frozenset({"contract_terminated", "contract_expired"}),
    "forms": frozenset({"submission_submitted", "submission_decided"}),
    "documents": frozenset({"extraction_deactivated"}),
    "all": frozenset({"owner_adapter_lifecycle"}),
}

_NON_TERMINAL_ASSESSMENT_STATUSES = (
    "planned",
    "dry_run_completed",
    "awaiting_owner_consumer",
    "conflict_manual_review",
)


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
                resource_kind="retention_rule",
                resource_id=None,
                outcome="denied",
                correlation_id=principal.correlation_id,
                metadata={"permission": permission},
            )
        raise


def _require_non_empty(value: str | None, field_name: str, *, max_len: int | None = None) -> str:
    if not isinstance(value, str):
        raise ValidationFailed(f"{field_name} must be a non-empty string")
    trimmed = value.strip()
    if not trimmed:
        raise ValidationFailed(f"{field_name} cannot be blank")
    if max_len is not None and len(trimmed) > max_len:
        raise ValidationFailed(f"{field_name} exceeds maximum length of {max_len}")
    return trimmed


def validate_retention_rule_inputs(
    *,
    rule_key: str,
    module_scope: str,
    data_class: str,
    anchor_event: str,
    retention_days: int,
    action: str,
    priority: int,
) -> tuple[str, str, str, str, int, str, int]:
    clean_key = _require_non_empty(rule_key, "rule_key", max_len=80)
    clean_class = _require_non_empty(data_class, "data_class", max_len=40)
    if module_scope not in ALLOWED_ANCHOR_EVENTS:
        raise ValidationFailed(f"Unsupported module_scope: {module_scope}")
    if anchor_event not in ALLOWED_ANCHOR_EVENTS[module_scope]:
        raise ValidationFailed(
            f"anchor_event '{anchor_event}' is invalid for module_scope '{module_scope}'"
        )
    if (
        isinstance(retention_days, bool)
        or not isinstance(retention_days, int)
        or retention_days <= 0
    ):
        raise ValidationFailed("retention_days must be a positive integer")
    if action not in VALID_ACTIONS:
        raise ValidationFailed(f"Unsupported retention action: {action}")
    if isinstance(priority, bool) or not isinstance(priority, int) or priority < 0:
        raise ValidationFailed("priority must be a non-negative integer")
    return clean_key, module_scope, clean_class, anchor_event, retention_days, action, priority


def _rule_view(rule: RetentionRule) -> dict[str, Any]:
    return {
        "id": str(rule.id),
        "rule_key": rule.rule_key,
        "version": rule.version,
        "module_scope": rule.module_scope,
        "data_class": rule.data_class,
        "anchor_event": rule.anchor_event,
        "retention_days": rule.retention_days,
        "action": rule.action,
        "priority": rule.priority,
        "effective_from": rule.effective_from.isoformat(),
        "effective_to": rule.effective_to.isoformat() if rule.effective_to else None,
        "status": rule.status,
        "created_by": str(rule.created_by),
        "created_at": rule.created_at.isoformat(),
    }


def _assessment_affected_by_rule(assessment: DeletionAssessment, rule: RetentionRule) -> bool:
    rule_id_str = str(rule.id)
    if assessment.retention_rule_id == rule.id:
        return True
    if rule_id_str in (assessment.conflict_rule_ids or []):
        return True
    return bool(
        assessment.retention_rule_id is None
        and (
            rule.module_scope == "all"
            or assessment.scope_module == "all"
            or assessment.scope_module == rule.module_scope
        )
    )


def _invalidate_assessments_for_rule(
    session: Session, tenant_id: uuid.UUID, rule: RetentionRule
) -> int:
    rows = list(
        session.execute(
            select(DeletionAssessment)
            .where(
                DeletionAssessment.tenant_id == tenant_id,
                DeletionAssessment.status.in_(_NON_TERMINAL_ASSESSMENT_STATUSES),
            )
            .order_by(DeletionAssessment.id.asc())
            .with_for_update()
        ).scalars()
    )
    stale_count = 0
    for assessment in rows:
        if _assessment_affected_by_rule(assessment, rule):
            assessment.status = "stale"
            assessment.stale_reevaluation_required = True
            stale_count += 1
    return stale_count


def create_retention_rule(
    ctx: PlatformContext,
    principal: Principal,
    *,
    rule_key: str,
    module_scope: str,
    data_class: str,
    anchor_event: str,
    retention_days: int,
    action: str,
    priority: int = 100,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.retention.manage")
    clean_key, clean_scope, clean_class, clean_anchor, clean_days, clean_action, clean_prio = (
        validate_retention_rule_inputs(
            rule_key=rule_key,
            module_scope=module_scope,
            data_class=data_class,
            anchor_event=anchor_event,
            retention_days=retention_days,
            action=action,
            priority=priority,
        )
    )

    now = _now_utc()
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        acquire_privacy_advisory_lock(session, principal.tenant_id)

        max_version = session.execute(
            select(func.coalesce(func.max(RetentionRule.version), 0)).where(
                RetentionRule.tenant_id == principal.tenant_id,
                RetentionRule.rule_key == clean_key,
            )
        ).scalar_one()

        rule = RetentionRule(
            tenant_id=principal.tenant_id,
            rule_key=clean_key,
            version=int(max_version) + 1,
            module_scope=clean_scope,
            data_class=clean_class,
            anchor_event=clean_anchor,
            retention_days=clean_days,
            action=clean_action,
            priority=clean_prio,
            # Draft rules carry a placeholder timestamp overwritten at activation after locks.
            effective_from=now,
            effective_to=None,
            status="draft",
            created_by=principal.user_id,
            created_at=now,
        )
        session.add(rule)
        try:
            session.flush()
        except IntegrityError as exc:
            raise Conflict(f"Retention rule '{clean_key}' version conflict") from exc

        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="retention.rule.create",
            resource_kind="retention_rule",
            resource_id=rule.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "rule_key": rule.rule_key,
                "version": rule.version,
                "module_scope": rule.module_scope,
                "status": rule.status,
            },
        )
        return _rule_view(rule)


def activate_retention_rule(
    ctx: PlatformContext,
    principal: Principal,
    *,
    rule_id: uuid.UUID,
) -> dict[str, Any]:
    """Immediate-only retention rule activation (SDD §4.2).

    Caller-supplied `effective_from` is intentionally unsupported.
    """
    _check_perm(ctx, principal, "privacy.retention.manage")
    if principal.kind != "human":
        raise Forbidden("Human principal required to activate a retention rule")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        # 1. Canonical advisory lock before row locks.
        acquire_privacy_advisory_lock(session, principal.tenant_id)

        target = session.execute(
            select(RetentionRule).where(
                RetentionRule.tenant_id == principal.tenant_id,
                RetentionRule.id == rule_id,
            )
        ).scalar_one_or_none()
        if target is None:
            raise NotFound("Retention rule not found")

        # 2. Lock all versions of (tenant_id, rule_key) in ascending ID order.
        versions = list(
            session.execute(
                select(RetentionRule)
                .where(
                    RetentionRule.tenant_id == principal.tenant_id,
                    RetentionRule.rule_key == target.rule_key,
                )
                .order_by(RetentionRule.id.asc())
                .with_for_update()
            ).scalars()
        )
        locked_target = next((r for r in versions if r.id == rule_id), None)
        if locked_target is None:
            raise NotFound("Retention rule not found")

        # 3. Capture canonical activation timestamp only after all locks are acquired.
        activation_ts: datetime = session.execute(text("SELECT clock_timestamp()")).scalar_one()

        if locked_target.status != "draft":
            raise Conflict("Only draft retention rules can be activated")
        if locked_target.effective_to is not None:
            raise RetentionRuleEffectiveWindowConflict(
                "Draft retention rule cannot have a non-NULL effective_to on activation"
            )

        prior_active = next((r for r in versions if r.status == "active"), None)
        stale_count = 0
        if prior_active is not None:
            if prior_active.effective_to is not None:
                raise RetentionRuleEffectiveWindowConflict(
                    "Prior active retention rule already has a non-NULL effective_to"
                )
            if prior_active.effective_from >= activation_ts:
                raise RetentionRuleEffectiveWindowConflict(
                    "Prior active retention rule effective_from is not before activation timestamp"
                )
            prior_active.effective_to = activation_ts
            prior_active.status = "superseded"
            stale_count += _invalidate_assessments_for_rule(
                session, principal.tenant_id, prior_active
            )

        locked_target.effective_from = activation_ts
        locked_target.status = "active"
        stale_count += _invalidate_assessments_for_rule(session, principal.tenant_id, locked_target)

        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="retention.rule.activate",
            resource_kind="retention_rule",
            resource_id=locked_target.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "rule_key": locked_target.rule_key,
                "version": locked_target.version,
                "module_scope": locked_target.module_scope,
                "status": locked_target.status,
                "stale_count": stale_count,
            },
            outbox_type=RETENTION_RULE_ACTIVATED,
            outbox_payload=retention_rule_activated_payload(
                rule_id=locked_target.id,
                rule_key=locked_target.rule_key,
                version=locked_target.version,
                module_scope=locked_target.module_scope,
            ),
        )
        return _rule_view(locked_target)


def retire_retention_rule(
    ctx: PlatformContext,
    principal: Principal,
    *,
    rule_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.retention.manage")
    if principal.kind != "human":
        raise Forbidden("Human principal required to retire a retention rule")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        acquire_privacy_advisory_lock(session, principal.tenant_id)

        rule = session.execute(
            select(RetentionRule)
            .where(
                RetentionRule.tenant_id == principal.tenant_id,
                RetentionRule.id == rule_id,
            )
            .order_by(RetentionRule.id.asc())
            .with_for_update()
        ).scalar_one_or_none()
        if rule is None:
            raise NotFound("Retention rule not found")
        if rule.status != "active":
            raise Conflict("Only active retention rules can be retired")

        retire_ts: datetime = session.execute(text("SELECT clock_timestamp()")).scalar_one()
        if rule.effective_to is None:
            if rule.effective_from >= retire_ts:
                raise RetentionRuleEffectiveWindowConflict(
                    "Retention rule effective_from is not before retirement timestamp"
                )
            rule.effective_to = retire_ts
        rule.status = "retired"

        stale_count = _invalidate_assessments_for_rule(session, principal.tenant_id, rule)
        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="retention.rule.retire",
            resource_kind="retention_rule",
            resource_id=rule.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "rule_key": rule.rule_key,
                "version": rule.version,
                "module_scope": rule.module_scope,
                "status": rule.status,
                "stale_count": stale_count,
            },
        )
        return _rule_view(rule)


def get_retention_rule(
    ctx: PlatformContext,
    principal: Principal,
    *,
    rule_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.read")
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        rule = session.execute(
            select(RetentionRule).where(
                RetentionRule.tenant_id == principal.tenant_id,
                RetentionRule.id == rule_id,
            )
        ).scalar_one_or_none()
        if rule is None:
            raise NotFound("Retention rule not found")
        return _rule_view(rule)


def list_retention_rules(
    ctx: PlatformContext,
    principal: Principal,
    *,
    status: str | None = None,
    module_scope: str | None = None,
    data_class: str | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_perm(ctx, principal, "privacy.read")
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    if status is not None and status not in VALID_STATUSES:
        raise ValidationFailed(f"Unsupported retention rule status filter: {status}")
    if module_scope is not None and module_scope not in ALLOWED_ANCHOR_EVENTS:
        raise ValidationFailed(f"Unsupported module_scope filter: {module_scope}")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        stmt = select(RetentionRule).where(RetentionRule.tenant_id == principal.tenant_id)
        if status is not None:
            stmt = stmt.where(RetentionRule.status == status)
        if module_scope is not None:
            stmt = stmt.where(RetentionRule.module_scope == module_scope)
        if data_class is not None and data_class.strip():
            stmt = stmt.where(RetentionRule.data_class == data_class.strip())
        rows = list(
            session.execute(
                stmt.order_by(RetentionRule.rule_key.asc(), RetentionRule.version.desc())
                .limit(limit)
                .offset(offset)
            ).scalars()
        )
        return [_rule_view(row) for row in rows]
