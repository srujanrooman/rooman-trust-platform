"""Integration tests for Step 19 Checkpoint 4.9 DSAR management (PostgreSQL, holds, RLS, events)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import InternalError, ProgrammingError
from trust.modules.privacy_compliance.dsar import (
    close_privacy_request,
    complete_privacy_request,
    create_privacy_request,
    get_privacy_request,
    list_privacy_requests,
    reject_privacy_request,
    start_privacy_request,
    verify_request_identity,
)
from trust.modules.privacy_compliance.events import (
    PRIVACY_REQUEST_FULFILLED,
    PRIVACY_REQUEST_RECEIVED,
    PRIVACY_REQUEST_REJECTED,
    PRIVACY_REQUEST_VERIFIED,
)
from trust.modules.privacy_compliance.evidence import register_evidence
from trust.modules.privacy_compliance.holds import place_legal_hold
from trust.modules.privacy_compliance.models import PrivacyRequestEvent
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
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


def _manual_scope(module: str = "vendors") -> dict[str, Any]:
    return {
        "mode": "manual_documented",
        "modules_covered": [module],
        "actions_recorded": [
            {
                "module": module,
                "action_taken": "exported_and_verified",
                "record_count": 2,
                "manual_ticket_ref": "TICKET-42",
            }
        ],
        "hold_checked": True,
        "blocking_hold_ids": [],
    }


def test_dsar_lifecycle_human_only_holds_evidence_rls_and_events(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    tenant_b = _seed_tenant(databases.owner)

    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset(
            {"privacy.read", "privacy.request.manage", "privacy.hold.manage"}
        ),
    )
    tenant_admin_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.request.manage"}),
    )
    reader_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read"}),
    )
    ai_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.request.manage"}),
        kind="ai",
    )
    external_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.request.manage"}),
        user_kind="external",
    )
    co_b = _make_principal(
        tenant_id=tenant_b,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.request.manage"}),
    )

    # RBAC checks.
    with pytest.raises(Forbidden):
        create_privacy_request(
            ctx,
            external_a,
            request_number="EXT-1",
            kind="access",
            subject_ref="subject:ext",
        )
    with pytest.raises(Forbidden):
        create_privacy_request(
            ctx,
            reader_a,
            request_number="READ-1",
            kind="access",
            subject_ref="subject:read",
        )

    # 1. Full access DSAR lifecycle: create -> verify -> start -> complete -> close.
    # Non-human can create & start, but NOT verify/reject/complete/close.
    access_req = create_privacy_request(
        ctx,
        ai_a,
        request_number="DSAR-2026-001",
        kind="access",
        subject_ref="subject:alice-1",
        subject_email="alice@example.com",
        requester_name="Alice",
    )
    access_id = uuid.UUID(access_req["id"])
    assert access_req["status"] == "received"

    # Cannot start before identity verification.
    with pytest.raises(Conflict):
        start_privacy_request(ctx, co_a, request_id=access_id)

    # AI cannot verify identity (HUMAN_ONLY).
    with pytest.raises(Forbidden):
        verify_request_identity(
            ctx, ai_a, request_id=access_id, verification_method="gov_id"
        )

    # Human tenant_admin (holds privacy.request.manage) verifies identity.
    verified = verify_request_identity(
        ctx,
        tenant_admin_a,
        request_id=access_id,
        verification_method="gov_id",
        verification_notes="Passport matched",
    )
    assert verified["status"] == "identity_verified"

    started = start_privacy_request(ctx, ai_a, request_id=access_id)
    assert started["status"] == "in_progress"

    # Register DSAR-linked evidence and test evidence_ref validation.
    dsar_ev = register_evidence(
        ctx,
        tenant_admin_a,
        title="Access Package",
        evidence_type="system_attestation",
        privacy_request_id=access_id,
    )
    # Disallowed audit-ref:<uuid> and arbitrary strings fail with ValidationFailed (422).
    for bad_ref in (
        f"audit-ref:{uuid.uuid4()}",
        "https://example.com/report",
        "arbitrary",
    ):
        with pytest.raises(ValidationFailed):
            complete_privacy_request(
                ctx,
                co_a,
                request_id=access_id,
                outcome="fulfilled",
                fulfilment_evidence_ref=bad_ref,
                fulfilment_scope_json=_manual_scope("forms"),
            )

    # AI cannot complete (HUMAN_ONLY).
    with pytest.raises(Forbidden):
        complete_privacy_request(
            ctx,
            ai_a,
            request_id=access_id,
            outcome="fulfilled",
            fulfilment_evidence_ref=f"evidence:{dsar_ev['id']}",
            fulfilment_scope_json=_manual_scope("forms"),
        )

    fulfilled = complete_privacy_request(
        ctx,
        co_a,
        request_id=access_id,
        outcome="fulfilled",
        fulfilment_evidence_ref=f"evidence:{dsar_ev['id']}",
        fulfilment_scope_json=_manual_scope("forms"),
    )
    assert fulfilled["status"] == "fulfilled"

    # AI cannot close; human closes.
    with pytest.raises(Forbidden):
        close_privacy_request(ctx, ai_a, request_id=access_id)
    closed_access = close_privacy_request(ctx, co_a, request_id=access_id)
    assert closed_access["status"] == "closed"
    assert closed_access["closed_outcome"] == "fulfilled"

    # 2. Erasure DSAR blocked by active legal hold -> cannot be 'fulfilled', can be 'partially_fulfilled' or 'rejected'.
    vendor_id = uuid.uuid4()
    hold = place_legal_hold(
        ctx,
        co_a,
        hold_code="LH-DSAR-1",
        scope_module="vendors",
        scope_subject_id=vendor_id,
        reason_code="LITIGATION",
        reason="Preserve vendor records",
    )
    erasure_req = create_privacy_request(
        ctx,
        co_a,
        request_number="DSAR-2026-002",
        kind="erasure",
        subject_ref=f"vendors:{vendor_id}",
    )
    erasure_id = uuid.UUID(erasure_req["id"])
    verify_request_identity(ctx, co_a, request_id=erasure_id, verification_method="kba")
    start_privacy_request(ctx, co_a, request_id=erasure_id)

    # Upload clean DSAR trust-object evidence directly for trust-object:// ref verification.
    obj_key = f"{tenant_a}/privacy/dsar/{erasure_id}/partial-proof.pdf"
    ctx.objects.put(ctx.objects.released, obj_key, b"%PDF-1.4\n%%EOF")

    with pytest.raises(Conflict, match="legal hold"):
        complete_privacy_request(
            ctx,
            co_a,
            request_id=erasure_id,
            outcome="fulfilled",
            fulfilment_evidence_ref=f"trust-object://{obj_key}",
            fulfilment_scope_json=_manual_scope("vendors"),
        )

    partial = complete_privacy_request(
        ctx,
        co_a,
        request_id=erasure_id,
        outcome="partially_fulfilled",
        fulfilment_evidence_ref=f"trust-object://{obj_key}",
        fulfilment_scope_json=_manual_scope("vendors"),
        outcome_reason="Vendors held under active litigation hold; other records erased",
    )
    assert partial["status"] == "partially_fulfilled"
    assert partial["legal_hold_blocked"] is True
    assert partial["blocking_hold_ids"] == [hold["id"]]
    assert partial["reason_code"] == "LEGAL_HOLD_ACTIVE"
    assert partial["fulfilment_scope_json"]["blocking_hold_ids"] == [hold["id"]]

    closed_partial = close_privacy_request(ctx, co_a, request_id=erasure_id)
    assert closed_partial["closed_outcome"] == "partially_fulfilled"
    assert closed_partial["legal_hold_blocked"] is True
    assert closed_partial["blocking_hold_ids"] == [hold["id"]]

    # 3. Rejection with LEGAL_HOLD_ACTIVE (only when hold blocks) & non-held rejection failure.
    erasure_rej = create_privacy_request(
        ctx,
        co_a,
        request_number="DSAR-2026-003",
        kind="erasure",
        subject_ref=f"vendors:{vendor_id}",
    )
    erasure_rej_id = uuid.UUID(erasure_rej["id"])
    rejected = reject_privacy_request(
        ctx,
        co_a,
        request_id=erasure_rej_id,
        reason_code="LEGAL_HOLD_ACTIVE",
        outcome_reason="Active legal hold prevents erasure",
    )
    assert rejected["status"] == "rejected"
    assert rejected["legal_hold_blocked"] is True
    assert rejected["blocking_hold_ids"] == [hold["id"]]

    non_held = create_privacy_request(
        ctx,
        co_a,
        request_number="DSAR-2026-004",
        kind="erasure",
        subject_ref=f"vendors:{uuid.uuid4()}",
    )
    with pytest.raises(Conflict):
        reject_privacy_request(
            ctx,
            co_a,
            request_id=uuid.UUID(non_held["id"]),
            reason_code="LEGAL_HOLD_ACTIVE",
            outcome_reason="No hold exists",
        )

    # 4. Append-only privacy_request_event trigger & Tenant B RLS isolation.
    detail = get_privacy_request(ctx, reader_a, request_id=access_id)
    assert [e["action"] for e in detail["events"]] == [
        "create",
        "verify_identity",
        "start",
        "complete",
        "close",
    ]
    assert list_privacy_requests(ctx, co_b) == []
    with pytest.raises(NotFound):
        get_privacy_request(ctx, co_b, request_id=access_id)
    with pytest.raises(NotFound):
        close_privacy_request(ctx, co_b, request_id=access_id)

    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        ev_id = s.execute(
            select(PrivacyRequestEvent.id)
            .where(PrivacyRequestEvent.request_id == access_id)
            .limit(1)
        ).scalar_one()
        with pytest.raises((ProgrammingError, InternalError)):
            s.execute(
                text(
                    "UPDATE privacy_request_event SET reason = 'tamper' WHERE id = :id"
                ),
                {"id": ev_id},
            )
            s.flush()

    # Verify PII-free OutboxEvents and AuditEvents in a fresh tenant_session.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        outbox_types = list(
            s.execute(
                select(OutboxEvent.type).where(
                    OutboxEvent.tenant_id == tenant_a,
                    OutboxEvent.type.in_(
                        (
                            PRIVACY_REQUEST_RECEIVED,
                            PRIVACY_REQUEST_VERIFIED,
                            PRIVACY_REQUEST_FULFILLED,
                            PRIVACY_REQUEST_REJECTED,
                        )
                    ),
                )
            ).scalars()
        )
        assert set(outbox_types) == {
            PRIVACY_REQUEST_RECEIVED,
            PRIVACY_REQUEST_VERIFIED,
            PRIVACY_REQUEST_FULFILLED,
            PRIVACY_REQUEST_REJECTED,
        }
        audits = list(
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_a,
                    AuditEvent.resource_kind == "privacy_request",
                )
            ).scalars()
        )
        for row in audits:
            assert "subject_email" not in row.event_metadata
            assert "requester_name" not in row.event_metadata
            assert "verification_notes" not in row.event_metadata
            assert "outcome_reason" not in row.event_metadata


def test_dsar_duplicates_reject_close_rollback_integrity_and_concurrency(
    api, databases, monkeypatch: pytest.MonkeyPatch
) -> None:  # type: ignore[no-untyped-def]
    import threading

    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset(
            {
                "privacy.read",
                "privacy.request.manage",
                "privacy.hold.manage",
                "privacy.evidence.manage",
            }
        ),
    )

    # 1. Duplicate request_number returns 409 Conflict without duplicate events.
    r1 = create_privacy_request(
        ctx,
        co_a,
        request_number="DSAR-DUP-1",
        kind="access",
        subject_ref="subject:dup-1",
    )
    r1_id = uuid.UUID(r1["id"])
    with pytest.raises(Conflict):
        create_privacy_request(
            ctx,
            co_a,
            request_number="DSAR-DUP-1",
            kind="access",
            subject_ref="subject:dup-1",
        )
    assert len(get_privacy_request(ctx, co_a, request_id=r1_id)["events"]) == 1

    # 2. Reject from in_progress and close from rejected.
    verify_request_identity(ctx, co_a, request_id=r1_id, verification_method="kba")
    start_privacy_request(ctx, co_a, request_id=r1_id)
    rejected = reject_privacy_request(
        ctx,
        co_a,
        request_id=r1_id,
        reason_code="REQUEST_WITHDRAWN",
        outcome_reason="Subject withdrew request during processing",
    )
    assert rejected["status"] == "rejected"
    closed_rej = close_privacy_request(ctx, co_a, request_id=r1_id)
    assert closed_rej["status"] == "closed"
    assert closed_rej["closed_outcome"] == "rejected"

    # 3. Transaction rollback when emit_privacy_event fails leaves zero partial state.
    r_rb = create_privacy_request(
        ctx,
        co_a,
        request_number="DSAR-RB-1",
        kind="access",
        subject_ref="subject:rb-1",
    )
    r_rb_id = uuid.UUID(r_rb["id"])

    import trust.modules.privacy_compliance.dsar as dsar_mod

    orig_emit = dsar_mod.emit_privacy_event

    def _boom_emit(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("outbox_write_failed")

    monkeypatch.setattr(dsar_mod, "emit_privacy_event", _boom_emit)
    with pytest.raises(RuntimeError, match="outbox_write_failed"):
        verify_request_identity(
            ctx, co_a, request_id=r_rb_id, verification_method="gov_id"
        )
    monkeypatch.setattr(dsar_mod, "emit_privacy_event", orig_emit)

    rb_after = get_privacy_request(ctx, co_a, request_id=r_rb_id)
    assert rb_after["status"] == "received"
    assert [e["action"] for e in rb_after["events"]] == ["create"]
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        verified_outbox = list(
            s.execute(
                select(OutboxEvent.id).where(
                    OutboxEvent.tenant_id == tenant_a,
                    OutboxEvent.type == PRIVACY_REQUEST_VERIFIED,
                    OutboxEvent.payload["request_id"].astext == str(r_rb_id),
                )
            ).scalars()
        )
        assert verified_outbox == []

    # 4. Uploaded evidence SHA-256 mismatch vs matching hash on DSAR fulfilment.
    verify_request_identity(ctx, co_a, request_id=r_rb_id, verification_method="gov_id")
    start_privacy_request(ctx, co_a, request_id=r_rb_id)
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    uploaded_ev = register_evidence(
        ctx,
        co_a,
        title="Uploaded DSAR Proof",
        evidence_type="uploaded_file",
        privacy_request_id=r_rb_id,
        file_name="dsar.pdf",
        data=pdf_bytes,
    )
    uploaded_ev_id = uuid.UUID(uploaded_ev["id"])
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        from trust.modules.privacy_compliance.models import EvidenceItem

        ev_row = s.get(EvidenceItem, uploaded_ev_id)
        assert ev_row is not None and ev_row.storage_key is not None
        ev_key = ev_row.storage_key

    # Tamper released bytes -> ValidationFailed without leaking storage_key.
    ctx.objects.objects[(ctx.objects.released, ev_key)] = b"tampered-dsar-bytes"  # type: ignore[attr-defined]
    with pytest.raises(ValidationFailed) as exc_info:
        complete_privacy_request(
            ctx,
            co_a,
            request_id=r_rb_id,
            outcome="fulfilled",
            fulfilment_evidence_ref=f"evidence:{uploaded_ev_id}",
            fulfilment_scope_json=_manual_scope("forms"),
        )
    assert ev_key not in str(exc_info.value)
    assert get_privacy_request(ctx, co_a, request_id=r_rb_id)["status"] == "in_progress"

    # Restore valid bytes -> succeeds.
    ctx.objects.objects[(ctx.objects.released, ev_key)] = pdf_bytes  # type: ignore[attr-defined]
    done = complete_privacy_request(
        ctx,
        co_a,
        request_id=r_rb_id,
        outcome="fulfilled",
        fulfilment_evidence_ref=f"evidence:{uploaded_ev_id}",
        fulfilment_scope_json=_manual_scope("forms"),
    )
    assert done["status"] == "fulfilled"

    # 5. Concurrent simultaneous verify_request_identity calls -> 1 succeeds, 1 gets 409 Conflict.
    r_conc = create_privacy_request(
        ctx,
        co_a,
        request_number="DSAR-CONC-1",
        kind="access",
        subject_ref="subject:conc-1",
    )
    r_conc_id = uuid.UUID(r_conc["id"])
    verify_barrier = threading.Barrier(2)
    verify_outcomes: list[str] = []

    def _do_verify() -> None:
        verify_barrier.wait(timeout=5)
        try:
            verify_request_identity(
                ctx, co_a, request_id=r_conc_id, verification_method="gov_id"
            )
            verify_outcomes.append("ok")
        except Conflict:
            verify_outcomes.append("conflict")

    t1 = threading.Thread(target=_do_verify)
    t2 = threading.Thread(target=_do_verify)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)
    assert sorted(verify_outcomes) == ["conflict", "ok"]
    conc_events = get_privacy_request(ctx, co_a, request_id=r_conc_id)["events"]
    assert [e["action"] for e in conc_events] == ["create", "verify_identity"]

    # 6. Concurrent place_legal_hold vs complete_privacy_request (erasure) -> serialized cleanly.
    held_vendor = uuid.uuid4()
    r_hold_conc = create_privacy_request(
        ctx,
        co_a,
        request_number="DSAR-HOLD-CONC-1",
        kind="erasure",
        subject_ref=f"vendors:{held_vendor}",
    )
    r_hold_conc_id = uuid.UUID(r_hold_conc["id"])
    verify_request_identity(
        ctx, co_a, request_id=r_hold_conc_id, verification_method="kba"
    )
    start_privacy_request(ctx, co_a, request_id=r_hold_conc_id)
    hold_ev = register_evidence(
        ctx,
        co_a,
        title="Erasure Log",
        evidence_type="system_attestation",
        privacy_request_id=r_hold_conc_id,
    )

    hold_barrier = threading.Barrier(2)
    hold_results: dict[str, str] = {}

    def _place_hold() -> None:
        hold_barrier.wait(timeout=5)
        place_legal_hold(
            ctx,
            co_a,
            hold_code="LH-CONC-DSAR",
            scope_module="vendors",
            scope_subject_id=held_vendor,
            reason_code="LITIGATION",
            reason="Concurrent hold test",
        )
        hold_results["hold"] = "placed"

    def _complete_erasure() -> None:
        hold_barrier.wait(timeout=5)
        try:
            complete_privacy_request(
                ctx,
                co_a,
                request_id=r_hold_conc_id,
                outcome="fulfilled",
                fulfilment_evidence_ref=f"evidence:{hold_ev['id']}",
                fulfilment_scope_json=_manual_scope("vendors"),
            )
            hold_results["dsar"] = "fulfilled"
        except Conflict:
            hold_results["dsar"] = "blocked"

    th = threading.Thread(target=_place_hold)
    td = threading.Thread(target=_complete_erasure)
    th.start()
    td.start()
    th.join(timeout=10)
    td.join(timeout=10)

    assert hold_results["hold"] == "placed"
    assert hold_results["dsar"] in ("blocked", "fulfilled")
    final_dsar = get_privacy_request(ctx, co_a, request_id=r_hold_conc_id)
    if hold_results["dsar"] == "blocked":
        assert final_dsar["status"] == "in_progress"
    else:
        assert final_dsar["status"] == "fulfilled"
