"""Retention & dry-run deletion assessment service (Step 19 Checkpoint 4.4)."""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.errors import RetentionAnchorUnavailable
from trust.modules.privacy_compliance.events import (
    RETENTION_DELETION_PLANNED,
    deletion_planned_payload,
    emit_privacy_event,
)
from trust.modules.privacy_compliance.holds import (
    SqlAlchemyLegalHoldPort,
    acquire_privacy_advisory_lock,
)
from trust.modules.privacy_compliance.models import (
    DeletionAssessment,
    LegalHold,
    PrivacyRequest,
    RetentionRule,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, NotFound, ValidationFailed
from trust.shared.privacy_ports import (
    LEGAL_HOLD_SCOPE_MODULES,
    OWNER_MODULES,
    LegalHoldPort,
    RetentionEligibilityPort,
    parse_subject_ref,
)

DEFAULT_PAGE_LIMIT = 100
MAX_PAGE_LIMIT = 200
_ORDERED_OWNER_MODULES = ("vendors", "contracts", "forms", "documents")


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
                resource_kind="deletion_assessment",
                resource_id=None,
                outcome="denied",
                correlation_id=principal.correlation_id,
                metadata={"permission": permission},
            )
        raise


def resolve_retention_rules(
    rules: list[RetentionRule],
) -> tuple[RetentionRule | None, list[RetentionRule]]:
    """Deterministic retention conflict resolution (SDD §4.2).

    1. Highest `priority` wins.
    2. Equal `priority`: longest `retention_days` wins.
    3. Equal `priority` and equal `retention_days` with conflicting `action`s -> manual review.
    """
    if not rules:
        return None, []
    max_priority = max(r.priority for r in rules)
    top_priority = [r for r in rules if r.priority == max_priority]
    max_days = max(r.retention_days for r in top_priority)
    top_candidates = sorted(
        [r for r in top_priority if r.retention_days == max_days],
        key=lambda r: str(r.id),
    )
    distinct_actions = {r.action for r in top_candidates}
    if len(distinct_actions) > 1:
        return None, top_candidates
    return top_candidates[0], []


def _validate_assessment_target(
    *,
    scope_module: str,
    subject_ref: str,
    subject_id: uuid.UUID | None,
    retention_rule_id: uuid.UUID | None,
    data_class: str | None,
) -> tuple[str, str, uuid.UUID | None, list[str]]:
    if scope_module not in LEGAL_HOLD_SCOPE_MODULES:
        raise ValidationFailed(f"Unsupported scope_module: {scope_module}")
    if not isinstance(subject_ref, str) or not subject_ref.strip():
        raise ValidationFailed("subject_ref must be a non-empty string")
    trimmed_ref = subject_ref.strip()
    if len(trimmed_ref) > 200:
        raise ValidationFailed("subject_ref exceeds maximum length of 200")

    if trimmed_ref == "*":
        if subject_id is not None:
            raise ValidationFailed("subject_id must be NULL for rule-wide '*' assessments")
        if retention_rule_id is None and (not data_class or not data_class.strip()):
            raise ValidationFailed(
                "Rule-wide '*' assessment requires retention_rule_id or data_class"
            )
        targets = list(_ORDERED_OWNER_MODULES) if scope_module == "all" else [scope_module]
        return scope_module, "*", None, targets

    prefix, canonical_val = parse_subject_ref(trimmed_ref)
    if prefix == "subject":
        raise RetentionAnchorUnavailable(
            "subject:<opaque_ref> is unsupported until an owner module implements a deterministic lookup contract"
        )

    normalized_ref = f"{prefix}:{canonical_val}"
    ref_uuid = uuid.UUID(canonical_val)

    if prefix in OWNER_MODULES:
        if scope_module != "all" and prefix != scope_module:
            raise ValidationFailed(
                f"subject_ref module '{prefix}' does not match scope_module '{scope_module}'"
            )
        if subject_id is not None and subject_id != ref_uuid:
            raise ValidationFailed("subject_id does not match module-qualified subject_ref UUID")
        return scope_module, normalized_ref, ref_uuid, [prefix]

    # prefix == "vendor"
    if subject_id is not None and scope_module == "vendors" and subject_id != ref_uuid:
        raise ValidationFailed("subject_id does not match vendor:<uuid> subject_ref")
    targets = list(_ORDERED_OWNER_MODULES) if scope_module == "all" else [scope_module]
    return scope_module, normalized_ref, subject_id, targets


def _assessment_view(row: DeletionAssessment) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "privacy_request_id": str(row.privacy_request_id) if row.privacy_request_id else None,
        "retention_rule_id": str(row.retention_rule_id) if row.retention_rule_id else None,
        "scope_module": row.scope_module,
        "subject_id": str(row.subject_id) if row.subject_id else None,
        "subject_ref": row.subject_ref,
        "retention_start_at": row.retention_start_at.isoformat()
        if row.retention_start_at
        else None,
        "retention_expires_at": row.retention_expires_at.isoformat()
        if row.retention_expires_at
        else None,
        "dry_run": row.dry_run,
        "hold_blocked": row.hold_blocked,
        "blocking_hold_ids": list(row.blocking_hold_ids),
        "conflict_rule_ids": list(row.conflict_rule_ids),
        "stale_reevaluation_required": row.stale_reevaluation_required,
        "idempotency_key": row.idempotency_key,
        "status": row.status,
        "summary_json": row.summary_json,
        "assessed_at": row.assessed_at.isoformat(),
        "created_by": str(row.created_by),
        "created_at": row.created_at.isoformat(),
    }


def _check_sweep_holds(
    session: Session,
    tenant_id: uuid.UUID,
    target_modules: list[str],
) -> tuple[list[str], list[str]]:
    scopes = tuple({"all", *target_modules})
    rows = list(
        session.execute(
            select(LegalHold)
            .where(
                LegalHold.tenant_id == tenant_id,
                LegalHold.status == "active",
                LegalHold.scope_module.in_(scopes),
                LegalHold.scope_subject_id.is_(None),
                LegalHold.scope_subject_ref.is_(None),
            )
            .order_by(LegalHold.id.asc())
            .with_for_update()
        ).scalars()
    )
    hold_ids = [str(r.id) for r in rows]
    reason_codes = list(dict.fromkeys(r.reason_code for r in rows))
    return hold_ids, reason_codes


def create_deletion_assessment(
    ctx: PlatformContext,
    principal: Principal,
    *,
    scope_module: str,
    subject_ref: str,
    subject_id: uuid.UUID | None = None,
    privacy_request_id: uuid.UUID | None = None,
    retention_rule_id: uuid.UUID | None = None,
    data_class: str | None = None,
    idempotency_key: str | None = None,
    as_of: datetime | None = None,
    hold_port: LegalHoldPort | None = None,
    owner_adapters: Mapping[str, RetentionEligibilityPort] | None = None,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.retention.manage")

    clean_idem = (
        idempotency_key.strip()
        if isinstance(idempotency_key, str) and idempotency_key.strip()
        else None
    )
    if clean_idem is not None and len(clean_idem) > 120:
        raise ValidationFailed("idempotency_key exceeds maximum length of 120")

    norm_scope, norm_ref, norm_subject_id, target_modules = _validate_assessment_target(
        scope_module=scope_module,
        subject_ref=subject_ref,
        subject_id=subject_id,
        retention_rule_id=retention_rule_id,
        data_class=data_class,
    )

    active_hold_port = hold_port or SqlAlchemyLegalHoldPort()
    adapters = owner_adapters or {}

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        acquire_privacy_advisory_lock(session, principal.tenant_id)
        eval_time = as_of or session.execute(text("SELECT clock_timestamp()")).scalar_one()

        if clean_idem is not None:
            existing = session.execute(
                select(DeletionAssessment).where(
                    DeletionAssessment.tenant_id == principal.tenant_id,
                    DeletionAssessment.idempotency_key == clean_idem,
                )
            ).scalar_one_or_none()
            if existing is not None:
                return _assessment_view(existing)

        if privacy_request_id is not None:
            req = session.execute(
                select(PrivacyRequest.id).where(
                    PrivacyRequest.tenant_id == principal.tenant_id,
                    PrivacyRequest.id == privacy_request_id,
                )
            ).scalar_one_or_none()
            if req is None:
                raise NotFound("Privacy request not found")

        # 1. Lock and evaluate candidate active retention rules (table 1: retention_rule, id ASC).
        rule_stmt = (
            select(RetentionRule)
            .where(
                RetentionRule.tenant_id == principal.tenant_id,
                RetentionRule.status == "active",
                RetentionRule.effective_from <= eval_time,
                (RetentionRule.effective_to.is_(None) | (eval_time < RetentionRule.effective_to)),
            )
            .order_by(RetentionRule.id.asc())
            .with_for_update()
        )
        if retention_rule_id is not None:
            rule_stmt = rule_stmt.where(RetentionRule.id == retention_rule_id)
        else:
            if data_class is not None and data_class.strip():
                rule_stmt = rule_stmt.where(RetentionRule.data_class == data_class.strip())
            if len(target_modules) == 1:
                rule_stmt = rule_stmt.where(
                    RetentionRule.module_scope.in_(("all", target_modules[0]))
                )

        candidate_rules = list(session.execute(rule_stmt).scalars())
        if retention_rule_id is not None and not candidate_rules:
            raise ValidationFailed("Specified retention_rule_id is not active at evaluation time")

        winning_rule, conflict_rules = resolve_retention_rules(candidate_rules)
        conflict_rule_ids = [str(r.id) for r in conflict_rules]

        # 2. Check active legal holds (table 2: legal_hold, id ASC via LegalHoldPort).
        all_hold_ids: list[str] = []
        all_reason_codes: list[str] = []
        if norm_ref == "*":
            all_hold_ids, all_reason_codes = _check_sweep_holds(
                session, principal.tenant_id, target_modules
            )
        else:
            for mod in target_modules:
                mod_subject_id = (
                    norm_subject_id
                    if norm_ref.startswith(f"{mod}:") or norm_ref.startswith("vendor:")
                    else None
                )
                hold_status = active_hold_port.has_active_hold(
                    session,
                    principal.tenant_id,
                    subject_module=mod,
                    subject_id=mod_subject_id,
                    subject_ref=norm_ref,
                )
                for hid in hold_status.hold_ids:
                    hid_str = str(hid)
                    if hid_str not in all_hold_ids:
                        all_hold_ids.append(hid_str)
                for rc in hold_status.reason_codes:
                    if rc not in all_reason_codes:
                        all_reason_codes.append(rc)

        hold_blocked = bool(all_hold_ids)

        # 3. Build per-module assessment summary (never omit targeted or non-targeted modules).
        modules_summary: dict[str, Any] = {}
        final_status: str
        selected_rule_id: uuid.UUID | None = winning_rule.id if winning_rule else None

        if conflict_rules:
            final_status = "conflict_manual_review"
            selected_rule_id = None
            for mod in _ORDERED_OWNER_MODULES:
                if mod in target_modules:
                    modules_summary[mod] = {
                        "status": "conflict_manual_review",
                        "reason_code": "RETENTION_RULE_CONFLICT",
                        "candidate_count": None,
                    }
                else:
                    modules_summary[mod] = {
                        "status": "not_targeted_by_subject_ref",
                        "reason_code": "SUBJECT_SCOPED_TO_OTHER_MODULE",
                    }
        elif hold_blocked:
            final_status = "blocked_by_hold"
            for mod in _ORDERED_OWNER_MODULES:
                if mod in target_modules:
                    modules_summary[mod] = {
                        "status": "blocked_by_hold",
                        "reason_code": all_reason_codes[0]
                        if all_reason_codes
                        else "LEGAL_HOLD_ACTIVE",
                        "candidate_count": None,
                    }
                else:
                    modules_summary[mod] = {
                        "status": "not_targeted_by_subject_ref",
                        "reason_code": "SUBJECT_SCOPED_TO_OTHER_MODULE",
                    }
        elif winning_rule is None:
            final_status = "planned"
            for mod in _ORDERED_OWNER_MODULES:
                if mod in target_modules:
                    modules_summary[mod] = {
                        "status": "planned",
                        "reason_code": "NO_ACTIVE_RETENTION_RULE",
                        "candidate_count": None,
                    }
                else:
                    modules_summary[mod] = {
                        "status": "not_targeted_by_subject_ref",
                        "reason_code": "SUBJECT_SCOPED_TO_OTHER_MODULE",
                    }
        else:
            any_deferred = False
            for mod in _ORDERED_OWNER_MODULES:
                if mod not in target_modules:
                    modules_summary[mod] = {
                        "status": "not_targeted_by_subject_ref",
                        "reason_code": "SUBJECT_SCOPED_TO_OTHER_MODULE",
                    }
                    continue
                adapter = adapters.get(mod)
                if adapter is None:
                    any_deferred = True
                    modules_summary[mod] = {
                        "status": "awaiting_owner_consumer",
                        "reason_code": "OWNER_ADAPTER_NOT_CONFIGURED",
                        "candidate_count": None,
                    }
                    continue
                res = adapter.assess_eligibility(
                    session,
                    principal.tenant_id,
                    rule_id=winning_rule.id,
                    anchor_event=winning_rule.anchor_event,
                    as_of=eval_time,
                    subject_id=norm_subject_id,
                    subject_ref=norm_ref,
                )
                modules_summary[mod] = {
                    "status": res.status,
                    "reason_code": res.reason_code,
                    "candidate_count": res.candidate_count,
                }
            final_status = "awaiting_owner_consumer" if any_deferred else "dry_run_completed"

        summary_json: dict[str, Any] = {
            "modules": modules_summary,
            "winning_rule_id": str(winning_rule.id) if winning_rule else None,
            "winning_action": winning_rule.action if winning_rule else None,
            "hold_reason_codes": all_reason_codes,
        }

        now = _now_utc()
        assessment = DeletionAssessment(
            tenant_id=principal.tenant_id,
            privacy_request_id=privacy_request_id,
            retention_rule_id=selected_rule_id,
            scope_module=norm_scope,
            subject_id=norm_subject_id,
            subject_ref=norm_ref,
            retention_start_at=None,
            retention_expires_at=None,
            dry_run=True,
            hold_blocked=hold_blocked,
            blocking_hold_ids=all_hold_ids,
            conflict_rule_ids=conflict_rule_ids,
            stale_reevaluation_required=False,
            idempotency_key=clean_idem,
            status=final_status,
            summary_json=summary_json,
            assessed_at=eval_time,
            created_by=principal.user_id,
            created_at=now,
        )
        session.add(assessment)
        try:
            session.flush()
        except IntegrityError as exc:
            raise ValidationFailed("Deletion assessment constraint violation") from exc

        emit_privacy_event(
            session,
            tenant_id=principal.tenant_id,
            actor_id=principal.user_id,
            actor_kind=principal.kind,
            action="retention.deletion.plan",
            resource_kind="deletion_assessment",
            resource_id=assessment.id,
            correlation_id=principal.correlation_id,
            audit_metadata={
                "scope_module": assessment.scope_module,
                "status": assessment.status,
                "hold_blocked": assessment.hold_blocked,
                "blocking_hold_ids": all_hold_ids,
                "conflict_rule_ids": conflict_rule_ids,
            },
            outbox_type=RETENTION_DELETION_PLANNED,
            outbox_payload=deletion_planned_payload(
                assessment_id=assessment.id,
                scope_module=assessment.scope_module,
                status=assessment.status,
                hold_blocked=assessment.hold_blocked,
            ),
        )
        return _assessment_view(assessment)


def get_deletion_assessment(
    ctx: PlatformContext,
    principal: Principal,
    *,
    assessment_id: uuid.UUID,
) -> dict[str, Any]:
    _check_perm(ctx, principal, "privacy.read")
    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        row = session.execute(
            select(DeletionAssessment).where(
                DeletionAssessment.tenant_id == principal.tenant_id,
                DeletionAssessment.id == assessment_id,
            )
        ).scalar_one_or_none()
        if row is None:
            raise NotFound("Deletion assessment not found")
        return _assessment_view(row)


def list_deletion_assessments(
    ctx: PlatformContext,
    principal: Principal,
    *,
    status: str | None = None,
    scope_module: str | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_perm(ctx, principal, "privacy.read")
    if limit < 1 or limit > MAX_PAGE_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_PAGE_LIMIT}")
    if offset < 0:
        raise ValidationFailed("offset must be >= 0")
    if scope_module is not None and scope_module not in LEGAL_HOLD_SCOPE_MODULES:
        raise ValidationFailed(f"Unsupported scope_module filter: {scope_module}")

    with tenant_session(principal.tenant_id, ctx.engine, principal.user_id) as session:
        stmt = select(DeletionAssessment).where(DeletionAssessment.tenant_id == principal.tenant_id)
        if status is not None:
            stmt = stmt.where(DeletionAssessment.status == status)
        if scope_module is not None:
            stmt = stmt.where(DeletionAssessment.scope_module == scope_module)
        rows = list(
            session.execute(
                stmt.order_by(DeletionAssessment.assessed_at.desc(), DeletionAssessment.id.asc())
                .limit(limit)
                .offset(offset)
            ).scalars()
        )
        return [_assessment_view(row) for row in rows]
