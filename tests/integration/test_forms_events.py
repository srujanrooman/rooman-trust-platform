"""Step 16.9 integration tests: Forms outbox events, idempotency, concurrency, rollback, and RLS."""

from __future__ import annotations

import json
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, text

from trust.api.app import create_app
from trust.modules.forms import events as forms_events
from trust.modules.forms import service, submissions
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import build_context
from trust.shared.db import tenant_session
from trust.shared.outbox import InboxProcessed, OutboxEvent
from trust.shared.settings import Settings
from trust.workers.runner import process_forms_delivery

pytestmark = pytest.mark.integration

SCHEMA = {
    "sections": [
        {
            "key": "company",
            "title": "Company",
            "fields": [
                {"key": "legal_name", "label": "Legal Name", "type": "text", "required": True}
            ],
        }
    ]
}


def _make_tenant(databases, *, status: str = "active") -> uuid.UUID:  # type: ignore[no-untyped-def]
    tid = uuid.uuid4()
    with databases.owner.begin() as c:
        c.execute(
            text("INSERT INTO tenant (id, slug, name, status) VALUES (:id, :slug, :name, :st)"),
            {"id": tid, "slug": f"t-{tid.hex[:8]}", "name": f"T {tid.hex[:6]}", "st": status},
        )
    return tid


def _principal(
    tenant_id: uuid.UUID,
    perms: set[str],
    *,
    user_kind: str = "internal",
    vendor_id: uuid.UUID | None = None,
) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        tenant_id=tenant_id,
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind=user_kind,
        vendor_id=vendor_id,
        permissions=frozenset(perms),
        is_platform_admin=False,
        correlation_id=f"cid-{uuid.uuid4().hex[:8]}",
    )


def test_forms_outbox_delivery_is_idempotent_and_observes_vendor_events(
    databases,  # type: ignore[no-untyped-def]
) -> None:
    s = Settings(_env_file=None, env="test", database_url=databases.app_url)
    ctx = build_context(s, engine=databases.app)
    tid = _make_tenant(databases)
    suspended_tid = _make_tenant(databases, status="suspended")

    builder = _principal(tid, {"form.build", "form.read"})
    vendor_id = uuid.uuid4()
    ext_vendor = _principal(tid, {"form.submit"}, user_kind="external", vendor_id=vendor_id)
    reviewer = _principal(tid, {"form.read", "form.review"})

    form = service.create_form(
        ctx, builder, key="evt_form", title="Evt Form", audience="external", schema=SCHEMA
    )
    fid = uuid.UUID(form["id"])
    service.publish_form(ctx, builder, fid)

    sub = submissions.create_submission(ctx, ext_vendor, fid, answers={"legal_name": "Globex"})
    sid = uuid.UUID(sub["id"])
    submissions.submit_submission(ctx, ext_vendor, sid)

    # Vendor onboarding event is observed idempotently for open submissions.
    vendor_evt_id = uuid.uuid4()
    vendor_body = json.dumps(
        {
            "event_id": str(vendor_evt_id),
            "type": "vendor.onboarding.suspended",
            "schema_version": 1,
            "tenant_id": str(tid),
            "correlation_id": "cid-vendor-susp",
            "data": {"vendor_id": str(vendor_id), "status": "suspended"},
        }
    ).encode()
    assert process_forms_delivery(databases.app, vendor_body) is True
    assert process_forms_delivery(databases.app, vendor_body) is False

    # Review submission and deliver outbox `form.*` events idempotently.
    submissions.review_submission(ctx, reviewer, sid, decision="accepted")

    with tenant_session(tid, databases.app) as sess:
        outbox_rows = (
            sess.execute(select(OutboxEvent).order_by(OutboxEvent.created_at.asc())).scalars().all()
        )
        envelopes = [
            json.dumps(
                {
                    "event_id": str(r.id),
                    "type": r.type,
                    "schema_version": r.schema_version,
                    "tenant_id": str(r.tenant_id),
                    "correlation_id": r.correlation_id,
                    "data": r.payload,
                }
            ).encode()
            for r in outbox_rows
            if r.type.startswith("form.")
        ]
    assert len(envelopes) >= 3  # form.created, form.published, form.submission.submitted, accepted

    for env_bytes in envelopes:
        assert process_forms_delivery(databases.app, env_bytes) is True
        assert process_forms_delivery(databases.app, env_bytes) is False

    with tenant_session(tid, databases.app) as sess:
        vendor_obs = (
            sess.execute(
                select(AuditEvent).where(AuditEvent.action == "form.vendor_status_observed")
            )
            .scalars()
            .all()
        )
        processed = (
            sess.execute(select(AuditEvent).where(AuditEvent.action == "form.event_processed"))
            .scalars()
            .all()
        )
    assert len(vendor_obs) == 1
    assert len(processed) == len(envelopes)

    # Inactive/suspended tenant delivery is refused cleanly.
    inactive_body = json.dumps(
        {
            "event_id": str(uuid.uuid4()),
            "type": "form.published",
            "schema_version": 1,
            "tenant_id": str(suspended_tid),
            "correlation_id": "cid-susp",
            "data": {"form_id": str(fid)},
        }
    ).encode()
    assert process_forms_delivery(databases.app, inactive_body) is False


def test_forms_event_edge_cases_malformed_rls_concurrency_rollback_and_inprocess_dispatch(
    databases,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ta = _make_tenant(databases)
    tb = _make_tenant(databases)

    # 1) Malformed JSON raises (so worker NACKs to DLQ) and unknown event type returns False without inbox row.
    with pytest.raises(json.JSONDecodeError):
        process_forms_delivery(databases.app, b"not-valid-json")

    unknown_id = uuid.uuid4()
    unknown_body = json.dumps(
        {
            "event_id": str(unknown_id),
            "type": "unrelated.domain.event",
            "tenant_id": str(ta),
            "data": {},
        }
    ).encode()
    assert process_forms_delivery(databases.app, unknown_body) is False
    with tenant_session(ta, databases.app) as sess:
        assert (
            sess.execute(
                select(InboxProcessed).where(InboxProcessed.event_id == unknown_id)
            ).scalar_one_or_none()
            is None
        )

    # 2) Cross-tenant isolation: vendor event under Tenant B cannot observe Tenant A's open submission.
    s = Settings(_env_file=None, env="test", database_url=databases.app_url)
    ctx = build_context(s, engine=databases.app)
    builder_a = _principal(ta, {"form.build", "form.read"})
    vendor_id_a = uuid.uuid4()
    ext_a = _principal(ta, {"form.submit"}, user_kind="external", vendor_id=vendor_id_a)
    form_a = service.create_form(
        ctx, builder_a, key="rls_evt_form", title="RLS Evt", audience="external", schema=SCHEMA
    )
    service.publish_form(ctx, builder_a, uuid.UUID(form_a["id"]))
    submissions.create_submission(
        ctx, ext_a, uuid.UUID(form_a["id"]), answers={"legal_name": "Alpha"}
    )

    wrong_tenant_body = json.dumps(
        {
            "event_id": str(uuid.uuid4()),
            "type": "vendor.onboarding.suspended",
            "tenant_id": str(tb),
            "data": {"vendor_id": str(vendor_id_a), "status": "suspended"},
        }
    ).encode()
    assert process_forms_delivery(databases.app, wrong_tenant_body) is True
    with tenant_session(tb, databases.app) as sess_b:
        assert (
            sess_b.execute(
                select(AuditEvent).where(AuditEvent.action == "form.vendor_status_observed")
            )
            .scalars()
            .all()
            == []
        )

    # 3) Concurrent duplicate delivery: exactly one True, one False, no leaked uniqueness error.
    conc_evt_id = uuid.uuid4()
    conc_body = json.dumps(
        {
            "event_id": str(conc_evt_id),
            "type": "form.published",
            "tenant_id": str(ta),
            "correlation_id": "cid-conc",
            "data": {"form_id": form_a["id"]},
        }
    ).encode()
    barrier = threading.Barrier(2)

    def _deliver() -> bool:
        barrier.wait(timeout=10)
        return process_forms_delivery(databases.app, conc_body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        conc_results = list(pool.map(lambda _: _deliver(), range(2)))
    assert sorted(conc_results) == [False, True]
    with tenant_session(ta, databases.app) as sess_a:
        conc_audits = (
            sess_a.execute(
                select(AuditEvent).where(
                    AuditEvent.action == "form.event_processed",
                    AuditEvent.correlation_id == "cid-conc",
                )
            )
            .scalars()
            .all()
        )
        assert len(conc_audits) == 1

    # 4) Transaction rollback on handler failure, followed by clean retry.
    retry_evt_id = uuid.uuid4()
    retry_body = json.dumps(
        {
            "event_id": str(retry_evt_id),
            "type": "form.published",
            "tenant_id": str(ta),
            "correlation_id": "cid-retry",
            "data": {"form_id": form_a["id"]},
        }
    ).encode()
    orig_record = forms_events.record_tenant_event

    def _fail_audit(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("injected handler failure")

    monkeypatch.setattr(forms_events, "record_tenant_event", _fail_audit)
    with pytest.raises(RuntimeError, match="injected handler failure"):
        process_forms_delivery(databases.app, retry_body)

    with tenant_session(ta, databases.app) as sess_a:
        assert (
            sess_a.execute(
                select(InboxProcessed).where(InboxProcessed.event_id == retry_evt_id)
            ).scalar_one_or_none()
            is None
        )

    monkeypatch.setattr(forms_events, "record_tenant_event", orig_record)
    assert process_forms_delivery(databases.app, retry_body) is True
    assert process_forms_delivery(databases.app, retry_body) is False

    # 5) In-process ctx.dispatch_outbox(tid) via create_app().state.ctx remains idempotent.
    app = create_app(
        Settings(_env_file=None, env="test", database_url=databases.app_url),
        engine=databases.app,
    )
    app_ctx = app.state.ctx
    dispatched = app_ctx.dispatch_outbox(ta)
    assert dispatched >= 2  # form.created, form.published on ta not yet in inbox
    assert app_ctx.dispatch_outbox(ta) == 0
