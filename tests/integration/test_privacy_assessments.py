"""Integration tests for Step 19 Checkpoint 4.4 Retention Assessments (PostgreSQL, RLS, holds, conflicts)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from trust.modules.privacy_compliance.assessments import (
    create_deletion_assessment,
    get_deletion_assessment,
    list_deletion_assessments,
)
from trust.modules.privacy_compliance.errors import (
    RetentionAnchorUnavailable,
    ServiceUnavailable,
)
from trust.modules.privacy_compliance.events import RETENTION_DELETION_PLANNED
from trust.modules.privacy_compliance.holds import place_legal_hold, release_legal_hold
from trust.modules.privacy_compliance.models import DeletionAssessment, RetentionRule
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, NotFound
from trust.shared.outbox import OutboxEvent
from trust.shared.privacy_ports import RetentionEligibilityAssessment

pytestmark = pytest.mark.integration


def _make_principal(
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    permissions: frozenset[str],
    kind: str = "human",
    user_kind: str = "internal",
) -> Principal:
    return Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind=kind,
        user_kind=user_kind,
        vendor_id=None,
        permissions=permissions,
        is_platform_admin=False,
        correlation_id=f"corr-{uuid.uuid4().hex[:8]}",
    )


def _seed_tenant(owner_engine: Any) -> uuid.UUID:
    tid = uuid.uuid4()
    with owner_engine.begin() as conn:
        conn.execute(
            text("INSERT INTO tenant (id, name, slug) VALUES (:id, :name, :slug)"),
            {"id": tid, "name": f"Org {tid.hex[:6]}", "slug": f"org-{tid.hex[:8]}"},
        )
    return tid


def _seed_active_rule(
    app_engine: Any,
    *,
    tenant_id: uuid.UUID,
    user_id: uuid.UUID,
    rule_key: str,
    module_scope: str = "all",
    data_class: str = "vendor_pii",
    anchor_event: str = "owner_adapter_lifecycle",
    retention_days: int = 365,
    action: str = "delete",
    priority: int = 100,
) -> uuid.UUID:
    rid = uuid.uuid4()
    now = datetime.now(UTC)
    with tenant_session(tenant_id, app_engine, user_id) as s:
        s.add(
            RetentionRule(
                id=rid,
                tenant_id=tenant_id,
                rule_key=rule_key,
                version=1,
                module_scope=module_scope,
                data_class=data_class,
                anchor_event=anchor_event,
                retention_days=retention_days,
                action=action,
                priority=priority,
                effective_from=now - timedelta(days=1),
                effective_to=None,
                status="active",
                created_by=user_id,
                created_at=now,
            )
        )
    return rid


class _FailingAdapter:
    def __init__(self, exc: Exception) -> None:
        self._exc = exc

    def assess_eligibility(
        self, *_args: Any, **_kwargs: Any
    ) -> RetentionEligibilityAssessment:
        raise self._exc


def test_retention_assessment_deferred_conflicts_holds_rollback_and_rls(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    tenant_b = _seed_tenant(databases.owner)

    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset(
            {"privacy.read", "privacy.retention.manage", "privacy.hold.manage"}
        ),
    )
    reader_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read"}),
    )
    external_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.retention.manage"}),
        user_kind="external",
    )
    co_b = _make_principal(
        tenant_id=tenant_b,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.retention.manage"}),
    )

    # RBAC checks.
    with pytest.raises(Forbidden):
        create_deletion_assessment(
            ctx,
            external_a,
            scope_module="all",
            subject_ref="*",
            data_class="vendor_pii",
        )
    with pytest.raises(Forbidden):
        create_deletion_assessment(
            ctx, reader_a, scope_module="all", subject_ref="*", data_class="vendor_pii"
        )

    rule_id = _seed_active_rule(
        databases.app,
        tenant_id=tenant_a,
        user_id=co_a.user_id,
        rule_key="ALL-VENDOR-PII",
        module_scope="all",
        data_class="vendor_pii",
        anchor_event="owner_adapter_lifecycle",
        retention_days=365,
        action="delete",
        priority=100,
    )

    # 1. subject:<opaque_ref> must fail safely with 422 and persist no row.
    with pytest.raises(RetentionAnchorUnavailable):
        create_deletion_assessment(
            ctx,
            co_a,
            scope_module="all",
            subject_ref="subject:opaque-user-1",
            retention_rule_id=rule_id,
        )
    assert list_deletion_assessments(ctx, reader_a) == []

    # 2. Deferred vendor:<uuid> under scope_module='all' -> awaiting_owner_consumer with candidate_count=None.
    vendor_id = uuid.uuid4()
    deferred = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="all",
        subject_ref=f"vendor:{vendor_id}",
        retention_rule_id=rule_id,
        idempotency_key="idem-vendor-1",
    )
    assert deferred["status"] == "awaiting_owner_consumer"
    assert deferred["dry_run"] is True
    assert set(deferred["summary_json"]["modules"]) == {
        "vendors",
        "contracts",
        "forms",
        "documents",
    }
    assert "vault" not in deferred["summary_json"]["modules"]
    for mod in ("vendors", "contracts", "forms", "documents"):
        assert deferred["summary_json"]["modules"][mod] == {
            "status": "awaiting_owner_consumer",
            "reason_code": "OWNER_ADAPTER_NOT_CONFIGURED",
            "candidate_count": None,
        }

    # Idempotent replay returns the exact same assessment.
    replayed = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="all",
        subject_ref=f"vendor:{vendor_id}",
        retention_rule_id=rule_id,
        idempotency_key="idem-vendor-1",
    )
    assert replayed["id"] == deferred["id"]

    # 3. Module-qualified forms:<uuid> under scope_module='all' targets only forms.
    form_sub_id = uuid.uuid4()
    forms_only = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="all",
        subject_ref=f"forms:{form_sub_id}",
        retention_rule_id=rule_id,
    )
    assert forms_only["status"] == "awaiting_owner_consumer"
    assert (
        forms_only["summary_json"]["modules"]["forms"]["status"]
        == "awaiting_owner_consumer"
    )
    for other_mod in ("vendors", "contracts", "documents"):
        assert (
            forms_only["summary_json"]["modules"][other_mod]["status"]
            == "not_targeted_by_subject_ref"
        )

    # 3b. Module-qualified forms:<uuid> under scope_module='all' must NOT match a vendors-only rule,
    #     and MUST match forms-specific or all-scope rules.
    vendors_only_rule = _seed_active_rule(
        databases.app,
        tenant_id=tenant_a,
        user_id=co_a.user_id,
        rule_key="VENDORS-ONLY-CLASS",
        module_scope="vendors",
        data_class="forms_scoped_class",
        anchor_event="vendor_decided",
        retention_days=180,
        action="archive",
        priority=200,
    )
    forms_no_match = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="all",
        subject_ref=f"forms:{uuid.uuid4()}",
        data_class="forms_scoped_class",
    )
    assert forms_no_match["status"] == "planned"
    assert forms_no_match["retention_rule_id"] is None
    assert forms_no_match["summary_json"]["winning_rule_id"] is None
    assert str(vendors_only_rule) != forms_no_match["retention_rule_id"]

    forms_only_rule = _seed_active_rule(
        databases.app,
        tenant_id=tenant_a,
        user_id=co_a.user_id,
        rule_key="FORMS-ONLY-CLASS",
        module_scope="forms",
        data_class="forms_scoped_class",
        anchor_event="submission_decided",
        retention_days=180,
        action="delete",
        priority=100,
    )
    forms_matched = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="all",
        subject_ref=f"forms:{uuid.uuid4()}",
        data_class="forms_scoped_class",
    )
    assert forms_matched["status"] == "awaiting_owner_consumer"
    assert forms_matched["retention_rule_id"] == str(forms_only_rule)

    all_scope_higher_rule = _seed_active_rule(
        databases.app,
        tenant_id=tenant_a,
        user_id=co_a.user_id,
        rule_key="ALL-HIGHER-CLASS",
        module_scope="all",
        data_class="forms_scoped_class",
        anchor_event="owner_adapter_lifecycle",
        retention_days=365,
        action="archive",
        priority=150,
    )
    forms_all_matched = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="all",
        subject_ref=f"forms:{uuid.uuid4()}",
        data_class="forms_scoped_class",
    )
    assert forms_all_matched["status"] == "awaiting_owner_consumer"
    assert forms_all_matched["retention_rule_id"] == str(all_scope_higher_rule)

    # 4. Runtime adapter failure rolls back transaction atomically with zero persisted rows.
    for exc in (
        RetentionAnchorUnavailable("missing anchor"),
        ServiceUnavailable("down"),
    ):
        with pytest.raises(type(exc)):
            create_deletion_assessment(
                ctx,
                co_a,
                scope_module="all",
                subject_ref=f"forms:{uuid.uuid4()}",
                retention_rule_id=rule_id,
                idempotency_key=f"rollback-{type(exc).__name__}",
                owner_adapters={"forms": _FailingAdapter(exc)},
            )
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        rolled_back = s.execute(
            select(DeletionAssessment).where(
                DeletionAssessment.idempotency_key.like("rollback-%")
            )
        ).scalars()
        assert list(rolled_back) == []

    # 5. Active legal hold blocks assessment -> blocked_by_hold; releasing hold marks it stale.
    held_vendor_id = uuid.uuid4()
    hold = place_legal_hold(
        ctx,
        co_a,
        hold_code="LH-RET-1",
        scope_module="vendors",
        scope_subject_id=held_vendor_id,
        reason_code="LITIGATION",
        reason="Active litigation hold",
    )
    blocked = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="vendors",
        subject_ref=f"vendors:{held_vendor_id}",
        retention_rule_id=rule_id,
    )
    assert blocked["status"] == "blocked_by_hold"
    assert blocked["hold_blocked"] is True
    assert blocked["blocking_hold_ids"] == [hold["id"]]

    release_legal_hold(
        ctx, co_a, hold_id=uuid.UUID(hold["id"]), release_reason="Settled"
    )
    stale_view = get_deletion_assessment(
        ctx, reader_a, assessment_id=uuid.UUID(blocked["id"])
    )
    assert stale_view["status"] == "stale"
    assert stale_view["stale_reevaluation_required"] is True

    # 6. Conflicting retention rules (equal priority & retention_days, different actions) -> conflict_manual_review.
    conflict_rule_id = _seed_active_rule(
        databases.app,
        tenant_id=tenant_a,
        user_id=co_a.user_id,
        rule_key="ALL-VENDOR-PII-ARCHIVE",
        module_scope="all",
        data_class="vendor_pii",
        anchor_event="owner_adapter_lifecycle",
        retention_days=365,
        action="archive",
        priority=100,
    )
    conflict_res = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="all",
        subject_ref="*",
        data_class="vendor_pii",
    )
    assert conflict_res["status"] == "conflict_manual_review"
    assert conflict_res["retention_rule_id"] is None
    assert set(conflict_res["conflict_rule_ids"]) == {
        str(rule_id),
        str(conflict_rule_id),
    }

    # 7. Tenant RLS isolation.
    assert list_deletion_assessments(ctx, co_b) == []
    with pytest.raises(NotFound):
        get_deletion_assessment(ctx, co_b, assessment_id=uuid.UUID(deferred["id"]))

    # 8. PII-free AuditEvent and OutboxEvent verification.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        outbox = list(
            s.execute(
                select(OutboxEvent).where(
                    OutboxEvent.tenant_id == tenant_a,
                    OutboxEvent.type == RETENTION_DELETION_PLANNED,
                )
            ).scalars()
        )
        assert len(outbox) == 7
        assert outbox[0].schema_version == 1
        assert set(outbox[0].payload) == {
            "assessment_id",
            "scope_module",
            "status",
            "hold_blocked",
        }
        audits = list(
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_a,
                    AuditEvent.resource_kind == "deletion_assessment",
                    AuditEvent.action == "retention.deletion.plan",
                )
            ).scalars()
        )
        assert len(audits) == 7
