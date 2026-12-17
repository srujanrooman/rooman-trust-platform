"""Step 16.5 integration tests: Form submission lifecycle, review, scoping, history, and RLS."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from trust.modules.forms import service, submissions
from trust.modules.forms.models import FormSubmission, FormSubmissionHistory
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import build_context
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.outbox import OutboxEvent
from trust.shared.settings import Settings

pytestmark = pytest.mark.integration

CONDITIONAL_SCHEMA = {
    "sections": [
        {
            "key": "company",
            "title": "Company",
            "fields": [
                {"key": "legal_name", "label": "Legal Name", "type": "text", "required": True},
                {
                    "key": "country",
                    "label": "Country",
                    "type": "select",
                    "required": True,
                    "constraints": {"options": ["US", "IN"]},
                },
                {
                    "key": "tax_id",
                    "label": "US Tax ID",
                    "type": "text",
                    "visible_when": {"field": "country", "op": "eq", "value": "US"},
                    "required_when": {"field": "country", "op": "eq", "value": "US"},
                },
            ],
        }
    ]
}

SCHEMA_V2_EXTRA = {
    "sections": [
        {
            "key": "company",
            "title": "Company",
            "fields": [
                *CONDITIONAL_SCHEMA["sections"][0]["fields"],
                {"key": "duns_number", "label": "DUNS", "type": "text", "required": True},
            ],
        }
    ]
}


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
    kind: str = "human",
    user_kind: str = "internal",
    vendor_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
) -> Principal:
    return Principal(
        user_id=user_id or uuid.uuid4(),
        tenant_id=tenant_id,
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind=kind,
        user_kind=user_kind,
        vendor_id=vendor_id,
        permissions=frozenset(perms),
        is_platform_admin=False,
        correlation_id=f"cid-{uuid.uuid4().hex[:8]}",
    )


def _ctx(databases):  # type: ignore[no-untyped-def]
    s = Settings(_env_file=None, env="test", database_url=databases.app_url)
    return build_context(s, engine=databases.app)


def test_submission_lifecycle_conditional_validation_and_history(databases) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(databases)
    tid = _make_tenant(databases)
    builder = _principal(tid, {"form.build", "form.read"})
    submitter = _principal(tid, {"form.read", "form.submit"})
    reviewer = _principal(tid, {"form.read", "form.review"})

    form = service.create_form(
        ctx, builder, key="vendor_kyc", title="Vendor KYC", schema=CONDITIONAL_SCHEMA
    )
    fid = uuid.UUID(form["id"])
    service.publish_form(ctx, builder, fid)

    sub = submissions.create_submission(
        ctx, submitter, fid, answers={"legal_name": "Acme", "country": "US"}
    )
    sid = uuid.UUID(sub["id"])
    assert sub["status"] == "draft"

    # Missing conditional required field `tax_id` fails validation and rolls back cleanly.
    with pytest.raises(ValidationFailed) as exc_info:
        submissions.submit_submission(ctx, submitter, sid)
    assert any(e["field"] == "tax_id" for e in exc_info.value.extra["errors"])

    with tenant_session(tid, databases.app) as s:
        row = s.get(FormSubmission, sid)
        assert row is not None and row.status == "draft"
        assert (
            s.execute(select(OutboxEvent).where(OutboxEvent.type == "form.submission.submitted"))
            .scalars()
            .all()
            == []
        )
        assert (
            s.execute(select(AuditEvent).where(AuditEvent.action == "form.submission.submitted"))
            .scalars()
            .all()
            == []
        )
        assert len(s.execute(select(FormSubmissionHistory)).scalars().all()) == 1

    # Update draft with conditional field & submit.
    submissions.update_submission_draft(
        ctx, submitter, sid, answers={"legal_name": "Acme", "country": "US", "tax_id": "12-34567"}
    )
    submitted = submissions.submit_submission(ctx, submitter, sid)
    assert submitted["status"] == "submitted" and submitted["submitted_at"] is not None

    # Return for changes requires reason; resubmit; accept.
    with pytest.raises(ValidationFailed):
        submissions.review_submission(
            ctx, reviewer, sid, decision="returned_for_changes", reason=""
        )

    returned = submissions.review_submission(
        ctx,
        reviewer,
        sid,
        decision="returned_for_changes",
        reason="Provide full legal entity suffix",
    )
    assert returned["status"] == "returned_for_changes"

    # Returned submission can be edited as draft and then resubmitted.
    submissions.update_submission_draft(
        ctx,
        submitter,
        sid,
        answers={"legal_name": "Acme Corp", "country": "US", "tax_id": "12-34567"},
    )
    resubmitted = submissions.submit_submission(ctx, submitter, sid)
    assert resubmitted["status"] == "submitted"

    accepted = submissions.review_submission(ctx, reviewer, sid, decision="accepted")
    assert accepted["status"] == "accepted" and accepted["decided_by"] == str(reviewer.user_id)

    # Accepted submission is terminal.
    with pytest.raises(Conflict):
        submissions.update_submission_draft(ctx, submitter, sid, answers={"legal_name": "X"})
    with pytest.raises(Conflict):
        submissions.submit_submission(ctx, submitter, sid)
    with pytest.raises(Conflict):
        submissions.review_submission(ctx, reviewer, sid, decision="rejected", reason="late")

    detail = submissions.get_submission(ctx, reviewer, sid)
    transitions = [(h["from_status"], h["to_status"]) for h in detail["history"]]
    assert transitions == [
        (None, "draft"),
        ("draft", "submitted"),
        ("submitted", "returned_for_changes"),
        ("returned_for_changes", "submitted"),
        ("submitted", "accepted"),
    ]

    with tenant_session(tid, databases.app) as s:
        audit_actions = set(s.execute(select(AuditEvent.action)).scalars())
        outbox_types = set(s.execute(select(OutboxEvent.type)).scalars())
    assert {
        "form.submission.created",
        "form.submission.draft_updated",
        "form.submission.submitted",
        "form.submission.returned",
        "form.submission.accepted",
    } <= audit_actions
    assert {
        "form.submission.submitted",
        "form.submission.returned",
        "form.submission.accepted",
    } <= outbox_types

    # Reject flow on a second submission + terminal guard + history immutability under trust_app.
    sub2 = submissions.create_submission(
        ctx, submitter, fid, answers={"legal_name": "Beta", "country": "IN"}
    )
    sid2 = uuid.UUID(sub2["id"])
    submissions.submit_submission(ctx, submitter, sid2)
    with pytest.raises(ValidationFailed):
        submissions.review_submission(ctx, reviewer, sid2, decision="rejected")
    with pytest.raises(ValidationFailed):
        submissions.review_submission(ctx, reviewer, sid2, decision="rejected", reason="   ")
    rejected = submissions.review_submission(
        ctx, reviewer, sid2, decision="rejected", reason="Incomplete entity"
    )
    assert rejected["status"] == "rejected"

    # Rejected submission is terminal (cannot be edited, resubmitted, or reviewed again).
    with pytest.raises(Conflict):
        submissions.update_submission_draft(ctx, submitter, sid2, answers={"legal_name": "Y"})
    with pytest.raises(Conflict):
        submissions.submit_submission(ctx, submitter, sid2)
    with pytest.raises(Conflict):
        submissions.review_submission(ctx, reviewer, sid2, decision="accepted")

    with tenant_session(tid, databases.app) as s:
        audit_actions2 = set(s.execute(select(AuditEvent.action)).scalars())
        outbox_types2 = set(s.execute(select(OutboxEvent.type)).scalars())
        assert "form.submission.rejected" in audit_actions2
        assert "form.submission.rejected" in outbox_types2

        hist = s.execute(select(FormSubmissionHistory)).scalars().first()
        assert hist is not None
        with pytest.raises(DBAPIError):
            s.execute(text("DELETE FROM form_submission_history WHERE id = :hid"), {"hid": hist.id})


def test_version_pinning_and_form_state_guards(databases) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(databases)
    tid = _make_tenant(databases)
    builder = _principal(tid, {"form.build", "form.read"})
    submitter = _principal(tid, {"form.read", "form.submit"})

    draft_form = service.create_form(
        ctx, builder, key="pinned_form", title="Pinned", schema=CONDITIONAL_SCHEMA
    )
    fid = uuid.UUID(draft_form["id"])

    # Draft form cannot receive submissions.
    with pytest.raises(Conflict):
        submissions.create_submission(ctx, submitter, fid)

    pub_v1 = service.publish_form(ctx, builder, fid)
    v1_id = pub_v1["published_version"]["id"]

    sub_v1 = submissions.create_submission(
        ctx, submitter, fid, answers={"legal_name": "Pinned Co", "country": "IN"}
    )
    assert sub_v1["form_version_id"] == v1_id

    # Publish v2 with an extra required field; v1 submission still validates against v1.
    v2 = service.create_new_version(ctx, builder, fid, schema=SCHEMA_V2_EXTRA)
    service.publish_form(ctx, builder, fid, version_no=v2["version_no"])

    submitted_v1 = submissions.submit_submission(ctx, submitter, uuid.UUID(sub_v1["id"]))
    assert submitted_v1["status"] == "submitted"
    assert submitted_v1["form_version_id"] == v1_id

    # Archiving the form blocks new submissions and submitting existing drafts.
    sub_before_arch = submissions.create_submission(
        ctx, submitter, fid, answers={"legal_name": "A", "country": "IN", "duns_number": "123"}
    )
    service.archive_form(ctx, builder, fid)
    with pytest.raises(Conflict):
        submissions.submit_submission(ctx, submitter, uuid.UUID(sub_before_arch["id"]))


def test_submission_authz_human_only_four_eyes_vendor_scope_and_rls(databases) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(databases)
    ta, tb = _make_tenant(databases), _make_tenant(databases)
    builder = _principal(ta, {"form.build", "form.read"})
    submitter_with_review = _principal(ta, {"form.read", "form.submit", "form.review"})
    other_employee = _principal(ta, {"form.submit"})
    auditor = _principal(ta, {"form.read"})
    ai_reviewer = _principal(ta, {"form.review"}, kind="ai")
    service_reviewer = _principal(ta, {"form.review"}, kind="service")
    v_a, v_b = uuid.uuid4(), uuid.uuid4()
    ext_a = _principal(ta, {"form.submit"}, user_kind="external", vendor_id=v_a)
    ext_b = _principal(ta, {"form.submit"}, user_kind="external", vendor_id=v_b)
    tb_user = _principal(tb, {"form.read", "form.submit", "form.review"})

    int_form = service.create_form(
        ctx, builder, key="int_f", title="Internal", audience="internal", schema=CONDITIONAL_SCHEMA
    )
    service.publish_form(ctx, builder, uuid.UUID(int_form["id"]))

    ext_form = service.create_form(
        ctx, builder, key="ext_f", title="External", audience="external", schema=CONDITIONAL_SCHEMA
    )
    ext_fid = uuid.UUID(ext_form["id"])
    service.publish_form(ctx, builder, ext_fid)

    # Auditor without form.submit cannot create submissions.
    with pytest.raises(Forbidden):
        submissions.create_submission(ctx, auditor, ext_fid)

    # External vendor cannot access internal form or submit for another vendor.
    with pytest.raises(NotFound):
        submissions.create_submission(ctx, ext_a, uuid.UUID(int_form["id"]))
    with pytest.raises(Forbidden):
        submissions.create_submission(ctx, ext_a, ext_fid, vendor_id=v_b)

    sub_a = submissions.create_submission(
        ctx, ext_a, ext_fid, answers={"legal_name": "Vendor A", "country": "IN"}
    )
    sid_a = uuid.UUID(sub_a["id"])
    submissions.submit_submission(ctx, ext_a, sid_a)

    # External vendor B cannot see or mutate Vendor A's submission.
    assert submissions.list_submissions(ctx, ext_b) == []
    with pytest.raises(NotFound):
        submissions.get_submission(ctx, ext_b, sid_a)
    with pytest.raises(NotFound):
        submissions.update_submission_draft(ctx, ext_b, sid_a, answers={"legal_name": "Hijack"})
    with pytest.raises(NotFound):
        submissions.submit_submission(ctx, ext_b, sid_a)

    # Internal submitter's draft cannot be modified/submitted by another employee; self-review & non-human review blocked.
    sub_int = submissions.create_submission(
        ctx,
        submitter_with_review,
        uuid.UUID(int_form["id"]),
        answers={"legal_name": "Int", "country": "IN"},
    )
    sid_int = uuid.UUID(sub_int["id"])
    with pytest.raises(Forbidden):
        submissions.update_submission_draft(
            ctx, other_employee, sid_int, answers={"legal_name": "Steal"}
        )
    with pytest.raises(Forbidden):
        submissions.submit_submission(ctx, other_employee, sid_int)
    submissions.submit_submission(ctx, submitter_with_review, sid_int)

    with pytest.raises(Forbidden):
        submissions.review_submission(ctx, submitter_with_review, sid_int, decision="accepted")
    with pytest.raises(Forbidden):
        submissions.review_submission(ctx, ai_reviewer, sid_int, decision="accepted")
    with pytest.raises(Forbidden):
        submissions.review_submission(ctx, service_reviewer, sid_int, decision="accepted")
    with pytest.raises(Forbidden):
        submissions.review_submission(ctx, auditor, sid_int, decision="accepted")

    # Cross-tenant RLS isolation.
    assert submissions.list_submissions(ctx, tb_user) == []
    with pytest.raises(NotFound):
        submissions.get_submission(ctx, tb_user, sid_a)
    with pytest.raises(NotFound):
        submissions.review_submission(ctx, tb_user, sid_a, decision="accepted")
    with tenant_session(tb, databases.app) as sb:
        assert sb.execute(text("SELECT count(*) FROM form_submission")).scalar() == 0
        assert sb.execute(text("SELECT count(*) FROM form_submission_history")).scalar() == 0
