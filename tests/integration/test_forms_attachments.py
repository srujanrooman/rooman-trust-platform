"""Step 16.6 integration tests: Form attachment quarantine, scanning, retry, release, and security."""

from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import text
from trust.modules.forms import attachments, service, submissions
from trust.platform.authorization.policy import Principal
from trust.platform.context import build_context
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.files import EICAR, PayloadTooLarge, ScanVerdict, UnsupportedMedia
from trust.shared.settings import Settings
from trust.shared.storage import InMemoryObjectStore

pytestmark = pytest.mark.integration

FILE_SCHEMA = {
    "sections": [
        {
            "key": "docs",
            "title": "Documents",
            "fields": [
                {"key": "company_name", "label": "Company", "type": "text", "required": True},
                {"key": "soc2_report", "label": "SOC2 Report", "type": "file", "required": True},
            ],
        }
    ]
}

VALID_PDF = b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF"
ACTIVE_PDF = b"%PDF-1.4\n/JavaScript (app.alert(1))\n%%EOF"


def _make_tenant(databases) -> uuid.UUID:  # type: ignore[no-untyped-def]
    tid = uuid.uuid4()
    with databases.owner.begin() as c:
        c.execute(
            text("INSERT INTO tenant (id, slug, name) VALUES (:id, :slug, :name)"),
            {"id": tid, "slug": f"t-{tid.hex[:8]}", "name": f"Tenant {tid.hex[:6]}"},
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


def _ctx(databases, *, max_upload_bytes: int = 1024 * 1024):  # type: ignore[no-untyped-def]
    s = Settings(
        _env_file=None,
        env="test",
        database_url=databases.app_url,
        max_upload_bytes=max_upload_bytes,
    )
    ctx = build_context(s, engine=databases.app)
    ctx.objects = InMemoryObjectStore()
    return ctx


class _TimeoutScanner:
    def scan(self, data: bytes, content_type: str) -> ScanVerdict:
        raise TimeoutError("antivirus scan timed out")


class _InvalidVerdictScanner:
    def scan(self, data: bytes, content_type: str) -> ScanVerdict:
        return "clean"  # type: ignore[return-value]


def test_attachment_quarantine_scan_release_and_submission_satisfies_file_field(
    databases,  # type: ignore[no-untyped-def]
) -> None:
    ctx = _ctx(databases)
    store = ctx.objects
    assert isinstance(store, InMemoryObjectStore)
    tid = _make_tenant(databases)
    builder = _principal(tid, {"form.build", "form.read"})
    submitter = _principal(tid, {"form.read", "form.submit"})

    form = service.create_form(
        ctx, builder, key="sec_att", title="Security Att", schema=FILE_SCHEMA
    )
    fid = uuid.UUID(form["id"])
    service.publish_form(ctx, builder, fid)

    sub = submissions.create_submission(ctx, submitter, fid, answers={"company_name": "Acme Corp"})
    sid = uuid.UUID(sub["id"])

    # Cannot submit without the required file attachment.
    with pytest.raises(ValidationFailed):
        submissions.submit_submission(ctx, submitter, sid)

    # Malicious filename/extension spoof is sanitized & sniffed; clean PDF is released.
    att = attachments.upload_attachment(
        ctx,
        submitter,
        sid,
        field_key="soc2_report",
        filename="../../etc/passwd<script>.exe",
        data=VALID_PDF,
    )
    assert att["status"] == "released"
    assert att["content_type"] == "application/pdf"
    assert "storage_key" not in att
    assert ".." not in att["filename"] and "/" not in att["filename"]

    assert [k for (b, k) in store.objects if b == store.quarantine] == []
    assert len([k for (b, k) in store.objects if b == store.released]) == 1

    meta, raw = attachments.download_attachment(ctx, submitter, uuid.UUID(att["id"]))
    assert meta["id"] == att["id"]
    assert raw == VALID_PDF

    # Released attachment satisfies the required `file` field on submit.
    submitted = submissions.submit_submission(ctx, submitter, sid)
    assert submitted["status"] == "submitted"

    with pytest.raises(Conflict):
        attachments.upload_attachment(
            ctx, submitter, sid, field_key="soc2_report", filename="late.pdf", data=VALID_PDF
        )


def test_attachment_malware_vs_scanner_outage_retry_and_invalid_verdict(
    databases,  # type: ignore[no-untyped-def]
) -> None:
    ctx = _ctx(databases, max_upload_bytes=1024)
    store = ctx.objects
    assert isinstance(store, InMemoryObjectStore)
    tid = _make_tenant(databases)
    builder = _principal(tid, {"form.build", "form.read"})
    submitter = _principal(tid, {"form.read", "form.submit"})

    form = service.create_form(ctx, builder, key="rej_att", title="Reject Att", schema=FILE_SCHEMA)
    fid = uuid.UUID(form["id"])
    service.publish_form(ctx, builder, fid)
    sub = submissions.create_submission(ctx, submitter, fid, answers={"company_name": "Beta"})
    sid = uuid.UUID(sub["id"])

    # Content sniffing rejects binary disguised as .pdf; oversized & non-file field rejected.
    with pytest.raises(UnsupportedMedia):
        attachments.upload_attachment(
            ctx, submitter, sid, field_key="soc2_report", filename="fake.pdf", data=b"\x00\x01\x02"
        )
    with pytest.raises(PayloadTooLarge):
        attachments.upload_attachment(
            ctx, submitter, sid, field_key="soc2_report", filename="big.txt", data=b"a" * 2048
        )
    with pytest.raises(ValidationFailed):
        attachments.upload_attachment(
            ctx, submitter, sid, field_key="company_name", filename="a.pdf", data=VALID_PDF
        )
    with pytest.raises(ValidationFailed):
        attachments.upload_attachment(
            ctx, submitter, sid, field_key="missing_field", filename="a.pdf", data=VALID_PDF
        )

    # Confirmed malware / active PDF -> rejected and purged from both quarantine & released.
    eicar_att = attachments.upload_attachment(
        ctx, submitter, sid, field_key="soc2_report", filename="eicar.txt", data=EICAR
    )
    active_att = attachments.upload_attachment(
        ctx, submitter, sid, field_key="soc2_report", filename="active.pdf", data=ACTIVE_PDF
    )
    for rej in (eicar_att, active_att):
        assert rej["status"] == "rejected"
        with pytest.raises(Conflict):
            attachments.download_attachment(ctx, submitter, uuid.UUID(rej["id"]))
        with pytest.raises(Conflict):
            attachments.retry_attachment_scan(ctx, submitter, uuid.UUID(rej["id"]))
    assert store.objects == {}

    # Unknown/invalid scanner verdict -> remains quarantined and inaccessible.
    inv_att = attachments.upload_attachment(
        ctx,
        submitter,
        sid,
        field_key="soc2_report",
        filename="inv.pdf",
        data=VALID_PDF,
        scanner=_InvalidVerdictScanner(),
    )
    assert inv_att["status"] == "quarantined"
    assert inv_att["scan_result"] == "scan_invalid_verdict"
    with pytest.raises(Conflict):
        attachments.download_attachment(ctx, submitter, uuid.UUID(inv_att["id"]))

    # Scanner timeout/outage -> stays quarantined (not misclassified as malware), then retry succeeds.
    outage_att = attachments.upload_attachment(
        ctx,
        submitter,
        sid,
        field_key="soc2_report",
        filename="retry.pdf",
        data=VALID_PDF,
        scanner=_TimeoutScanner(),
    )
    outage_id = uuid.UUID(outage_att["id"])
    assert outage_att["status"] == "quarantined"
    assert outage_att["scan_result"] == "scan_unavailable: TimeoutError"
    assert len([k for (b, k) in store.objects if b == store.quarantine]) == 2
    assert [k for (b, k) in store.objects if b == store.released] == []

    # Quarantined attachments cannot be downloaded or satisfy submission.
    with pytest.raises(Conflict):
        attachments.download_attachment(ctx, submitter, outage_id)
    with pytest.raises(ValidationFailed):
        submissions.submit_submission(ctx, submitter, sid)

    # Controlled retry once scanner recovers -> releases attachment and purges quarantine.
    retried = attachments.retry_attachment_scan(ctx, submitter, outage_id)
    assert retried["status"] == "released"
    _, raw = attachments.download_attachment(ctx, submitter, outage_id)
    assert raw == VALID_PDF
    assert submissions.submit_submission(ctx, submitter, sid)["status"] == "submitted"


def test_attachment_authz_vendor_rls_and_db_failure_storage_cleanup(
    databases,  # type: ignore[no-untyped-def]
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _ctx(databases)
    store = ctx.objects
    assert isinstance(store, InMemoryObjectStore)
    ta, tb = _make_tenant(databases), _make_tenant(databases)
    builder = _principal(ta, {"form.build", "form.read"})
    auditor = _principal(ta, {"form.read"})
    other_employee = _principal(ta, {"form.read", "form.submit"})
    v_a, v_b = uuid.uuid4(), uuid.uuid4()
    ext_a = _principal(ta, {"form.submit"}, user_kind="external", vendor_id=v_a)
    ext_b = _principal(ta, {"form.submit"}, user_kind="external", vendor_id=v_b)
    tb_user = _principal(tb, {"form.read", "form.submit"})

    form = service.create_form(
        ctx, builder, key="ext_att", title="Ext Att", audience="external", schema=FILE_SCHEMA
    )
    fid = uuid.UUID(form["id"])
    service.publish_form(ctx, builder, fid)
    sub_a = submissions.create_submission(ctx, ext_a, fid, answers={"company_name": "V-A"})
    sid_a = uuid.UUID(sub_a["id"])

    # Unauthorized employee (non-owner) & auditor without form.submit cannot upload.
    with pytest.raises(Forbidden):
        attachments.upload_attachment(
            ctx, auditor, sid_a, field_key="soc2_report", filename="a.pdf", data=VALID_PDF
        )
    with pytest.raises(NotFound):
        attachments.upload_attachment(
            ctx, other_employee, sid_a, field_key="soc2_report", filename="a.pdf", data=VALID_PDF
        )

    att = attachments.upload_attachment(
        ctx, ext_a, sid_a, field_key="soc2_report", filename="soc2.pdf", data=VALID_PDF
    )
    att_id = uuid.UUID(att["id"])
    assert "storage_key" not in att

    # External vendor B and Tenant B cannot list, get, download, or upload to Vendor A's submission.
    for other in (ext_b, tb_user):
        with pytest.raises(NotFound):
            attachments.list_attachments(ctx, other, sid_a)
        with pytest.raises(NotFound):
            attachments.get_attachment(ctx, other, att_id)
        with pytest.raises(NotFound):
            attachments.download_attachment(ctx, other, att_id)
        with pytest.raises(NotFound):
            attachments.upload_attachment(
                ctx, other, sid_a, field_key="soc2_report", filename="x.pdf", data=VALID_PDF
            )

    with tenant_session(tb, databases.app) as sb:
        assert sb.execute(text("SELECT count(*) FROM form_attachment")).scalar() == 0

    # DB failure during release transaction must clean up the released object (no orphan accessible bytes).
    released_before = len([k for (b, k) in store.objects if b == store.released])

    def _fail_audit(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("db audit failure")

    # Let upload step 1 succeed, then fail during release audit_event.
    orig_audit = attachments.audit_event
    calls = {"n": 0}

    def _fail_on_second_audit(*args: object, **kwargs: object) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            _fail_audit()
        orig_audit(*args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(attachments, "audit_event", _fail_on_second_audit)
    with pytest.raises(RuntimeError, match="db audit failure"):
        attachments.upload_attachment(
            ctx, ext_a, sid_a, field_key="soc2_report", filename="db_fail.pdf", data=VALID_PDF
        )
    assert len([k for (b, k) in store.objects if b == store.released]) == released_before


def test_attachment_count_limit_boundary_and_concurrent_uploads(
    databases,  # type: ignore[no-untyped-def]
) -> None:
    ctx = _ctx(databases)
    tid = _make_tenant(databases)
    builder = _principal(tid, {"form.build", "form.read"})
    submitter = _principal(tid, {"form.read", "form.submit"})

    f = service.create_form(ctx, builder, key="att_cap", title="Attachment Cap", schema=FILE_SCHEMA)
    fid = uuid.UUID(f["id"])
    service.publish_form(ctx, builder, fid)
    sub = submissions.create_submission(ctx, submitter, fid, answers={"company_name": "Cap Co"})
    sid = uuid.UUID(sub["id"])

    # Failed upload (unsupported media) must not consume attachment slots.
    with pytest.raises(UnsupportedMedia):
        attachments.upload_attachment(
            ctx, submitter, sid, field_key="soc2_report", filename="bad.exe", data=b"MZ\x90\x00"
        )
    assert len(attachments.list_attachments(ctx, submitter, sid)) == 0

    # Upload 23 mixed attachments (released, quarantined via timeout, and rejected EICAR).
    for idx in range(21):
        res = attachments.upload_attachment(
            ctx,
            submitter,
            sid,
            field_key="soc2_report",
            filename=f"doc_{idx}.pdf",
            data=VALID_PDF,
        )
        assert res["status"] == "released"

    q_res = attachments.upload_attachment(
        ctx,
        submitter,
        sid,
        field_key="soc2_report",
        filename="stuck.pdf",
        data=VALID_PDF,
        scanner=_TimeoutScanner(),
    )
    assert q_res["status"] == "quarantined"

    r_res = attachments.upload_attachment(
        ctx,
        submitter,
        sid,
        field_key="soc2_report",
        filename="eicar.txt",
        data=EICAR,
    )
    assert r_res["status"] == "rejected"
    assert len(attachments.list_attachments(ctx, submitter, sid)) == 23

    # 6 concurrent uploads compete for the remaining 2 slots (25 total max).
    def _upload_one(i: int) -> str:
        out = attachments.upload_attachment(
            ctx,
            submitter,
            sid,
            field_key="soc2_report",
            filename=f"concurrent_{i}.pdf",
            data=VALID_PDF,
        )
        return str(out["id"])

    successes: list[str] = []
    failures: list[ValidationFailed] = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(_upload_one, i) for i in range(6)]
        for fut in futures:
            try:
                successes.append(fut.result())
            except ValidationFailed as exc:
                failures.append(exc)

    assert len(successes) == 2
    assert len(failures) == 4
    assert all(
        exc.extra.get("errors")
        == [
            {
                "field": "soc2_report",
                "message": "cannot exceed 25 attachments per submission",
            }
        ]
        for exc in failures
    )
    assert len(attachments.list_attachments(ctx, submitter, sid)) == 25

    # Sequential 26th upload also fails with structured 422 ValidationFailed.
    with pytest.raises(ValidationFailed, match="cannot exceed 25 attachments"):
        attachments.upload_attachment(
            ctx, submitter, sid, field_key="soc2_report", filename="26th.pdf", data=VALID_PDF
        )


def test_quarantine_retry_limit_concurrency_and_stuck_listing(
    databases,  # type: ignore[no-untyped-def]
) -> None:
    ctx = _ctx(databases)
    tid_a = _make_tenant(databases)
    tid_b = _make_tenant(databases)
    builder = _principal(tid_a, {"form.build", "form.read"})
    submitter = _principal(tid_a, {"form.read", "form.submit"})
    reviewer = _principal(tid_a, {"form.read", "form.review"})
    ext_vendor = _principal(
        tid_a, {"form.submit"}, user_kind="external", vendor_id=uuid.uuid4()
    )
    reviewer_b = _principal(tid_b, {"form.read", "form.review"})

    f = service.create_form(
        ctx, builder, key="q_ops", title="Quarantine Ops", schema=FILE_SCHEMA, audience="both"
    )
    fid = uuid.UUID(f["id"])
    service.publish_form(ctx, builder, fid)
    sub = submissions.create_submission(ctx, submitter, fid, answers={"company_name": "Ops Co"})
    sid = uuid.UUID(sub["id"])

    # 1) Sequential retry cap (5 allowed, 6th rejected with Conflict/InvalidTransition).
    q1 = attachments.upload_attachment(
        ctx,
        submitter,
        sid,
        field_key="soc2_report",
        filename="stuck_1.pdf",
        data=VALID_PDF,
        scanner=_TimeoutScanner(),
    )
    q1_id = uuid.UUID(q1["id"])
    for _ in range(5):
        res = attachments.retry_attachment_scan(ctx, submitter, q1_id, scanner=_TimeoutScanner())
        assert res["status"] == "quarantined"

    with pytest.raises(Conflict, match="retry limit"):
        attachments.retry_attachment_scan(ctx, submitter, q1_id, scanner=_TimeoutScanner())

    # 2) Concurrent retry requests cannot exceed MAX_ATTACHMENT_SCAN_RETRIES (5).
    q2 = attachments.upload_attachment(
        ctx,
        submitter,
        sid,
        field_key="soc2_report",
        filename="stuck_2.pdf",
        data=VALID_PDF,
        scanner=_TimeoutScanner(),
    )
    q2_id = uuid.UUID(q2["id"])
    for _ in range(3):
        attachments.retry_attachment_scan(ctx, submitter, q2_id, scanner=_TimeoutScanner())

    def _retry_once() -> str:
        out = attachments.retry_attachment_scan(ctx, submitter, q2_id, scanner=_TimeoutScanner())
        return str(out["status"])

    ok_retries = 0
    rejected_retries = 0
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = [pool.submit(_retry_once) for _ in range(5)]
        for fut in futs:
            try:
                assert fut.result() == "quarantined"
                ok_retries += 1
            except Conflict:
                rejected_retries += 1

    assert ok_retries == 2
    assert rejected_retries == 3

    with tenant_session(tid_a, databases.app, reviewer.user_id) as sa:
        retry_events = sa.execute(
            text(
                "SELECT count(*) FROM audit_event "
                "WHERE resource_id = :rid AND action = 'form.attachment.scan_retried'"
            ),
            {"rid": q2_id},
        ).scalar()
        exceeded_events = sa.execute(
            text(
                "SELECT count(*) FROM audit_event "
                "WHERE resource_id = :rid AND action = 'form.attachment.retry_limit_exceeded'"
            ),
            {"rid": q2_id},
        ).scalar()
    assert retry_events == 5
    assert exceeded_events == 3

    # 3) Stuck-quarantine listing: age q1 to >60m, keep q2 fresh.
    with databases.owner.begin() as conn:
        conn.execute(
            text(
                "UPDATE form_attachment "
                "SET created_at = now() - interval '65 minutes' "
                "WHERE id = :id"
            ),
            {"id": q1_id},
        )

    stuck = attachments.list_stuck_quarantined_attachments(ctx, reviewer)
    assert [item["id"] for item in stuck] == [str(q1_id)]
    assert stuck[0]["status"] == "quarantined"
    assert "storage_key" not in stuck[0]

    # Permission boundaries, parameter validation, and cross-tenant isolation.
    with pytest.raises(Forbidden):
        attachments.list_stuck_quarantined_attachments(ctx, ext_vendor)
    with pytest.raises(Forbidden):
        attachments.list_stuck_quarantined_attachments(ctx, submitter)
    with pytest.raises(ValidationFailed):
        attachments.list_stuck_quarantined_attachments(ctx, reviewer, limit=101)
    with pytest.raises(ValidationFailed):
        attachments.list_stuck_quarantined_attachments(ctx, reviewer, older_than_minutes=0)
    assert attachments.list_stuck_quarantined_attachments(ctx, reviewer_b) == []
