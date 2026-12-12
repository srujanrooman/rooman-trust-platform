"""Integration tests for Step 19 Checkpoint 4.5 Retention Rule management (PostgreSQL, concurrency, RLS)."""

from __future__ import annotations

import threading
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text
from trust.modules.privacy_compliance.assessments import (
    create_deletion_assessment,
    get_deletion_assessment,
)
from trust.modules.privacy_compliance.errors import RetentionRuleEffectiveWindowConflict
from trust.modules.privacy_compliance.events import RETENTION_RULE_ACTIVATED
from trust.modules.privacy_compliance.models import RetentionRule
from trust.modules.privacy_compliance.retention import (
    activate_retention_rule,
    create_retention_rule,
    get_retention_rule,
    list_retention_rules,
    retire_retention_rule,
)
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound
from trust.shared.outbox import OutboxEvent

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


def test_retention_rule_lifecycle_activation_supersession_retirement_and_rls(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    tenant_b = _seed_tenant(databases.owner)

    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.retention.manage"}),
    )
    reader_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read"}),
    )
    ai_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.retention.manage"}),
        kind="ai",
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
        create_retention_rule(
            ctx,
            external_a,
            rule_key="EXT-1",
            module_scope="forms",
            data_class="pii",
            anchor_event="submission_decided",
            retention_days=30,
            action="archive",
        )
    with pytest.raises(Forbidden):
        create_retention_rule(
            ctx,
            reader_a,
            rule_key="READ-1",
            module_scope="forms",
            data_class="pii",
            anchor_event="submission_decided",
            retention_days=30,
            action="archive",
        )

    # Create v1 draft.
    v1 = create_retention_rule(
        ctx,
        co_a,
        rule_key="FORMS-PII-RET",
        module_scope="forms",
        data_class="submission_pii",
        anchor_event="submission_decided",
        retention_days=365,
        action="archive",
        priority=100,
    )
    v1_id = uuid.UUID(v1["id"])
    assert v1["version"] == 1
    assert v1["status"] == "draft"

    # Non-human principal cannot activate (HUMAN_ONLY).
    with pytest.raises(Forbidden):
        activate_retention_rule(ctx, ai_a, rule_id=v1_id)

    # Activate v1 (clock_timestamp captured after locks).
    v1_active = activate_retention_rule(ctx, co_a, rule_id=v1_id)
    assert v1_active["status"] == "active"
    assert v1_active["effective_to"] is None
    ts1 = datetime.fromisoformat(v1_active["effective_from"])

    # Activating non-draft fails with Conflict (409).
    with pytest.raises(Conflict):
        activate_retention_rule(ctx, co_a, rule_id=v1_id)

    # Create a non-terminal assessment referencing v1.
    assessment = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="forms",
        subject_ref=f"forms:{uuid.uuid4()}",
        retention_rule_id=v1_id,
        as_of=ts1 + timedelta(seconds=1),
    )
    assert assessment["status"] == "awaiting_owner_consumer"

    # Create v2 draft and activate -> supersedes v1 with zero gap/overlap and invalidates assessment.
    v2 = create_retention_rule(
        ctx,
        co_a,
        rule_key="FORMS-PII-RET",
        module_scope="forms",
        data_class="submission_pii",
        anchor_event="submission_decided",
        retention_days=730,
        action="delete",
        priority=110,
    )
    v2_id = uuid.UUID(v2["id"])
    assert v2["version"] == 2

    v2_active = activate_retention_rule(ctx, co_a, rule_id=v2_id)
    assert v2_active["status"] == "active"
    ts2 = datetime.fromisoformat(v2_active["effective_from"])
    assert ts2 > ts1

    v1_superseded = get_retention_rule(ctx, reader_a, rule_id=v1_id)
    assert v1_superseded["status"] == "superseded"
    assert datetime.fromisoformat(v1_superseded["effective_to"]) == ts2

    # Half-open interval check at exact ts2 selects v2, not v1; before ts2 selects v1.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        at_ts2 = s.execute(
            select(RetentionRule.id).where(
                RetentionRule.tenant_id == tenant_a,
                RetentionRule.rule_key == "FORMS-PII-RET",
                RetentionRule.effective_from <= ts2,
                (
                    RetentionRule.effective_to.is_(None)
                    | (ts2 < RetentionRule.effective_to)
                ),
            )
        ).scalars()
        assert list(at_ts2) == [v2_id]

        before_ts2 = ts2 - timedelta(microseconds=1)
        at_before = s.execute(
            select(RetentionRule.id).where(
                RetentionRule.tenant_id == tenant_a,
                RetentionRule.rule_key == "FORMS-PII-RET",
                RetentionRule.effective_from <= before_ts2,
                (
                    RetentionRule.effective_to.is_(None)
                    | (before_ts2 < RetentionRule.effective_to)
                ),
            )
        ).scalars()
        assert list(at_before) == [v1_id]

    # Assessment referencing superseded v1 is now stale.
    stale_a = get_deletion_assessment(
        ctx, reader_a, assessment_id=uuid.UUID(assessment["id"])
    )
    assert stale_a["status"] == "stale"
    assert stale_a["stale_reevaluation_required"] is True

    # Draft with non-NULL effective_to is rejected on activation without mutating v2.
    v3_bad = create_retention_rule(
        ctx,
        co_a,
        rule_key="FORMS-PII-RET",
        module_scope="forms",
        data_class="submission_pii",
        anchor_event="submission_decided",
        retention_days=90,
        action="archive",
    )
    v3_bad_id = uuid.UUID(v3_bad["id"])
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        row = s.get(RetentionRule, v3_bad_id)
        assert row is not None
        row.effective_to = datetime.now(UTC) + timedelta(days=30)
    with pytest.raises(RetentionRuleEffectiveWindowConflict):
        activate_retention_rule(ctx, co_a, rule_id=v3_bad_id)
    assert get_retention_rule(ctx, reader_a, rule_id=v2_id)["status"] == "active"

    # Non-human cannot retire; human retires v2 and invalidates assessment referencing v2.
    with pytest.raises(Forbidden):
        retire_retention_rule(ctx, ai_a, rule_id=v2_id)
    a2 = create_deletion_assessment(
        ctx,
        co_a,
        scope_module="forms",
        subject_ref=f"forms:{uuid.uuid4()}",
        retention_rule_id=v2_id,
        as_of=ts2 + timedelta(seconds=1),
    )
    retired_v2 = retire_retention_rule(ctx, co_a, rule_id=v2_id)
    assert retired_v2["status"] == "retired"
    assert retired_v2["effective_to"] is not None
    assert (
        get_deletion_assessment(ctx, reader_a, assessment_id=uuid.UUID(a2["id"]))[
            "status"
        ]
        == "stale"
    )

    # Retiring already-retired fails with Conflict (409).
    with pytest.raises(Conflict):
        retire_retention_rule(ctx, co_a, rule_id=v2_id)

    # Tenant RLS isolation.
    assert list_retention_rules(ctx, co_b) == []
    with pytest.raises(NotFound):
        get_retention_rule(ctx, co_b, rule_id=v2_id)
    with pytest.raises(NotFound):
        activate_retention_rule(ctx, co_b, rule_id=v3_bad_id)

    # Audit and Outbox events emitted atomically.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        outbox = list(
            s.execute(
                select(OutboxEvent)
                .where(
                    OutboxEvent.tenant_id == tenant_a,
                    OutboxEvent.type == RETENTION_RULE_ACTIVATED,
                )
                .order_by(OutboxEvent.created_at.asc())
            ).scalars()
        )
        assert len(outbox) == 2
        assert outbox[0].payload == {
            "rule_id": str(v1_id),
            "rule_key": "FORMS-PII-RET",
            "version": 1,
            "module_scope": "forms",
        }
        audits = list(
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_a,
                    AuditEvent.resource_kind == "retention_rule",
                )
            ).scalars()
        )
        assert {a.action for a in audits} == {
            "authz.denied",
            "retention.rule.create",
            "retention.rule.activate",
            "retention.rule.retire",
        }


def test_retention_rule_activation_concurrency_clock_timestamp(api, databases) -> None:  # type: ignore[no-untyped-def]
    """Two-connection concurrency: Transaction B starts before A commits, blocks on advisory lock,
    captures clock_timestamp() after A commits, and supersedes A cleanly."""
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_id = _seed_tenant(databases.owner)
    co = _make_principal(
        tenant_id=tenant_id,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.retention.manage"}),
    )

    r1 = create_retention_rule(
        ctx,
        co,
        rule_key="CONC-KEY",
        module_scope="all",
        data_class="pii",
        anchor_event="owner_adapter_lifecycle",
        retention_days=30,
        action="archive",
    )
    r2 = create_retention_rule(
        ctx,
        co,
        rule_key="CONC-KEY",
        module_scope="all",
        data_class="pii",
        anchor_event="owner_adapter_lifecycle",
        retention_days=60,
        action="delete",
    )
    r1_id = uuid.UUID(r1["id"])
    r2_id = uuid.UUID(r2["id"])

    # Connection A holds the advisory lock; Connection B starts transaction, tries activate_retention_rule,
    # blocks until A commits r1 activation, then captures a later clock_timestamp() and supersedes r1.
    b_error: list[BaseException] = []
    b_result: list[dict[str, Any]] = []
    a_locked = threading.Event()

    def _run_a() -> None:
        with tenant_session(tenant_id, databases.app, co.user_id) as s:
            s.execute(
                text("SELECT pg_advisory_xact_lock(hashtext(:k))"),
                {"k": f"{tenant_id}:privacy_hold_retention"},
            )
            a_locked.set()
            # Keep lock briefly so B starts and blocks on the advisory lock.
            import time

            time.sleep(0.25)
            ts_a: datetime = s.execute(text("SELECT clock_timestamp()")).scalar_one()
            row = s.get(RetentionRule, r1_id)
            assert row is not None
            row.effective_from = ts_a
            row.status = "active"

    def _run_b() -> None:
        a_locked.wait(timeout=5)
        try:
            b_result.append(activate_retention_rule(ctx, co, rule_id=r2_id))
        except BaseException as exc:
            b_error.append(exc)

    ta = threading.Thread(target=_run_a)
    tb = threading.Thread(target=_run_b)
    ta.start()
    tb.start()
    ta.join(timeout=10)
    tb.join(timeout=10)

    assert not b_error, f"Concurrent activation B failed: {b_error}"
    assert len(b_result) == 1
    assert b_result[0]["status"] == "active"

    r1_final = get_retention_rule(ctx, co, rule_id=r1_id)
    assert r1_final["status"] == "superseded"
    assert r1_final["effective_to"] == b_result[0]["effective_from"]
