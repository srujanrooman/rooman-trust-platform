"""Integration tests for Step 19 Checkpoint 4.3 Legal Holds (PostgreSQL, RLS, locks, audit/outbox)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import InternalError, ProgrammingError
from trust.modules.privacy_compliance.events import (
    PRIVACY_LEGAL_HOLD_PLACED,
    PRIVACY_LEGAL_HOLD_RELEASED,
)
from trust.modules.privacy_compliance.holds import (
    SqlAlchemyLegalHoldPort,
    acquire_privacy_advisory_lock,
    get_legal_hold,
    list_legal_holds,
    place_legal_hold,
    release_legal_hold,
)
from trust.modules.privacy_compliance.models import DeletionAssessment, LegalHoldEvent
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


def test_legal_hold_lifecycle_permissions_rls_locking_and_events(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    tenant_b = _seed_tenant(databases.owner)

    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.hold.manage"}),
    )
    reader_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read"}),
    )
    ai_principal_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.hold.manage"}),
        kind="ai_agent",
    )
    external_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.hold.manage"}),
        user_kind="external",
    )
    co_b = _make_principal(
        tenant_id=tenant_b,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.hold.manage"}),
    )

    # External users and read-only users cannot place holds.
    with pytest.raises(Forbidden):
        place_legal_hold(
            ctx,
            external_a,
            hold_code="EXT-1",
            scope_module="vendors",
            reason_code="LITIGATION",
            reason="Should be denied",
        )
    with pytest.raises(Forbidden):
        place_legal_hold(
            ctx,
            reader_a,
            hold_code="READ-1",
            scope_module="vendors",
            reason_code="LITIGATION",
            reason="Should be denied",
        )

    vendor_id = uuid.uuid4()
    # Seed non-terminal deletion_assessments in tenant A (module-scoped + all-scope) to verify stale invalidation.
    assessment_id = uuid.uuid4()
    all_scope_assessment_id = uuid.uuid4()
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        now = datetime.now(UTC)
        s.add(
            DeletionAssessment(
                id=assessment_id,
                tenant_id=tenant_a,
                scope_module="vendors",
                subject_id=vendor_id,
                subject_ref=f"vendors:{vendor_id}",
                dry_run=True,
                hold_blocked=False,
                blocking_hold_ids=[],
                conflict_rule_ids=[],
                stale_reevaluation_required=False,
                status="awaiting_owner_consumer",
                summary_json={"modules": {}},
                assessed_at=now,
                created_by=co_a.user_id,
                created_at=now,
            )
        )
        s.add(
            DeletionAssessment(
                id=all_scope_assessment_id,
                tenant_id=tenant_a,
                scope_module="all",
                subject_id=None,
                subject_ref=f"vendors:{vendor_id}",
                dry_run=True,
                hold_blocked=False,
                blocking_hold_ids=[],
                conflict_rule_ids=[],
                stale_reevaluation_required=False,
                status="awaiting_owner_consumer",
                summary_json={"modules": {}},
                assessed_at=now,
                created_by=co_a.user_id,
                created_at=now,
            )
        )

    # Place ID-scoped legal hold in tenant A.
    hold = place_legal_hold(
        ctx,
        co_a,
        hold_code="LH-2026-001",
        scope_module="vendors",
        scope_subject_id=vendor_id,
        reason_code="LITIGATION_HOLD",
        reason="Sensitive free-text legal hold reason that must not leak via LegalHoldPort",
        notes="Initial placement",
    )
    hold_id = uuid.UUID(hold["id"])
    assert hold["status"] == "active"
    assert hold["scope_subject_id"] == str(vendor_id)

    # Duplicate hold_code in same tenant raises Conflict (409).
    with pytest.raises(Conflict):
        place_legal_hold(
            ctx,
            co_a,
            hold_code="LH-2026-001",
            scope_module="vendors",
            reason_code="LITIGATION_HOLD",
            reason="Duplicate",
        )

    # Assessments matching the hold (both module-scoped and all-scope) were invalidated to stale.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        a_row = s.get(DeletionAssessment, assessment_id)
        assert a_row is not None
        assert a_row.status == "stale"
        assert a_row.stale_reevaluation_required is True
        all_row = s.get(DeletionAssessment, all_scope_assessment_id)
        assert all_row is not None
        assert all_row.status == "stale"
        assert all_row.stale_reevaluation_required is True

    # LegalHoldPort checks inside caller-owned tenant_session + canonical advisory lock.
    port = SqlAlchemyLegalHoldPort()
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        acquire_privacy_advisory_lock(s, tenant_a)
        status = port.has_active_hold(
            s, tenant_a, subject_module="vendors", subject_id=vendor_id
        )
        assert status.blocked is True
        assert status.hold_ids == (hold_id,)
        assert status.reason_codes == ("LITIGATION_HOLD",)
        # Unrelated vendor in same tenant is not blocked by ID-scoped hold.
        other_status = port.has_active_hold(
            s, tenant_a, subject_module="vendors", subject_id=uuid.uuid4()
        )
        assert other_status.blocked is False
        assert other_status.hold_ids == ()

    # Tenant B cannot see Tenant A's hold via service or LegalHoldPort (RLS isolation).
    assert list_legal_holds(ctx, co_b) == []
    with pytest.raises(NotFound):
        get_legal_hold(ctx, co_b, hold_id=hold_id)
    with tenant_session(tenant_b, databases.app, co_b.user_id) as s:
        acquire_privacy_advisory_lock(s, tenant_b)
        b_status = port.has_active_hold(
            s, tenant_b, subject_module="vendors", subject_id=vendor_id
        )
        assert b_status.blocked is False

    # Non-human principal cannot release a legal hold (HUMAN_ONLY).
    with pytest.raises(Forbidden):
        release_legal_hold(
            ctx,
            ai_principal_a,
            hold_id=hold_id,
            release_reason="Automated release attempt",
        )

    # Human compliance officer releases the hold.
    released = release_legal_hold(
        ctx,
        co_a,
        hold_id=hold_id,
        release_reason="Matter settled",
        notes="Closed by counsel",
    )
    assert released["status"] == "released"
    assert released["release_reason"] == "Matter settled"

    # Releasing again raises Conflict (409).
    with pytest.raises(Conflict):
        release_legal_hold(
            ctx, co_a, hold_id=hold_id, release_reason="Duplicate release"
        )

    # Append-only LegalHoldEvent history recorded both transitions and cannot be mutated/deleted.
    detail = get_legal_hold(ctx, reader_a, hold_id=hold_id)
    assert [ev["event_type"] for ev in detail["events"]] == ["placed", "released"]

    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        ev_id = s.execute(
            select(LegalHoldEvent.id).where(LegalHoldEvent.hold_id == hold_id).limit(1)
        ).scalar_one()
        with pytest.raises((ProgrammingError, InternalError)):
            s.execute(
                text("UPDATE legal_hold_event SET notes = 'tamper' WHERE id = :id"),
                {"id": ev_id},
            )
            s.flush()

    # Verify PII-safe AuditEvent and OutboxEvent records in tenant A.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        outbox_rows = list(
            s.execute(
                select(OutboxEvent)
                .where(
                    OutboxEvent.tenant_id == tenant_a,
                    OutboxEvent.type.in_(
                        (PRIVACY_LEGAL_HOLD_PLACED, PRIVACY_LEGAL_HOLD_RELEASED)
                    ),
                )
                .order_by(OutboxEvent.created_at.asc())
            ).scalars()
        )
        assert len(outbox_rows) == 2
        assert outbox_rows[0].type == PRIVACY_LEGAL_HOLD_PLACED
        assert outbox_rows[0].payload == {
            "hold_id": str(hold_id),
            "scope_module": "vendors",
            "reason_code": "LITIGATION_HOLD",
        }
        assert outbox_rows[1].type == PRIVACY_LEGAL_HOLD_RELEASED
        assert outbox_rows[1].payload == {
            "hold_id": str(hold_id),
            "scope_module": "vendors",
        }

        audit_rows = list(
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_a,
                    AuditEvent.resource_kind == "legal_hold",
                    AuditEvent.resource_id == hold_id,
                )
            ).scalars()
        )
        assert {r.action for r in audit_rows} == {
            "privacy.legal_hold.place",
            "privacy.legal_hold.release",
        }
        for row in audit_rows:
            assert "reason" not in row.event_metadata
            assert "release_reason" not in row.event_metadata
