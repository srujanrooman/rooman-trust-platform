"""Step 16.4 integration tests: Form builder, versioning, publishing, immutability, RLS, authz."""

from __future__ import annotations

import threading
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import select, text

from trust.modules.forms import service
from trust.modules.forms.models import Form, FormVersion
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import build_context
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.outbox import OutboxEvent
from trust.shared.settings import Settings

pytestmark = pytest.mark.integration

SCHEMA_V1 = {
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
                    "constraints": {"options": ["IN", "US"]},
                },
            ],
        }
    ]
}

SCHEMA_V2 = {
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
                    "constraints": {"options": ["IN", "US", "GB"]},
                },
                {
                    "key": "gstin",
                    "label": "GSTIN",
                    "type": "text",
                    "visible_when": {"field": "country", "op": "eq", "value": "IN"},
                    "required_when": {"field": "country", "op": "eq", "value": "IN"},
                },
            ],
        }
    ]
}


def _make_tenant(databases, slug: str | None = None) -> uuid.UUID:  # type: ignore[no-untyped-def]
    tid = uuid.uuid4()
    with databases.owner.begin() as c:
        c.execute(
            text("INSERT INTO tenant (id, slug, name) VALUES (:i, :s, :n)"),
            {"i": tid, "s": slug or f"t-{tid.hex[:10]}", "n": "Forms Test Org"},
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


def _ctx(databases):  # type: ignore[no-untyped-def]
    s = Settings(_env_file=None, env="test", database_url=databases.app_url)
    return build_context(s, engine=databases.app)


def test_create_draft_update_publish_immutability_and_new_draft(databases) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(databases)
    tid = _make_tenant(databases)
    builder = _principal(tid, {"form.build", "form.read"})

    created = service.create_form(
        ctx,
        builder,
        key="vendor_intake",
        title="Vendor Intake",
        audience="external",
        schema=SCHEMA_V1,
    )
    fid = uuid.UUID(created["id"])
    v1_id = uuid.UUID(created["current_version_id"])
    assert created["status"] == "draft" and created["current_version_no"] == 1

    # Duplicate key rejected with 409.
    with pytest.raises(Conflict):
        service.create_form(ctx, builder, key="vendor_intake", title="Dup", schema=SCHEMA_V1)

    # Draft version is mutable before publish.
    updated_v1 = service.save_draft_version(ctx, builder, fid, schema=SCHEMA_V1)
    assert updated_v1["version_no"] == 1 and updated_v1["immutable"] is False

    # Submission helper refuses unpublished draft version.
    with tenant_session(tid, databases.app) as s, pytest.raises(ValidationFailed):
        service.get_published_version_for_submission(s, fid, v1_id)

    # Publish v1 -> becomes immutable; repeated publish rejected (409).
    pub = service.publish_form(ctx, builder, fid)
    assert pub["status"] == "published" and pub["published_version"]["immutable"] is True
    with pytest.raises(Conflict):
        service.publish_form(ctx, builder, fid)

    # Editing a published form creates v2 draft and leaves v1 untouched and immutable.
    v2 = service.save_draft_version(ctx, builder, fid, schema=SCHEMA_V2)
    assert v2["version_no"] == 2 and v2["immutable"] is False

    detail = service.get_form(ctx, builder, fid)
    by_no = {v["version_no"]: v for v in detail["versions"]}
    assert by_no[1]["immutable"] is True
    assert len(by_no[1]["schema"]["sections"][0]["fields"]) == 2
    assert by_no[2]["immutable"] is False
    assert len(by_no[2]["schema"]["sections"][0]["fields"]) == 3

    # Exact published v1 remains valid for historical/in-flight submission validation.
    with tenant_session(tid, databases.app) as s:
        exact_v1 = service.get_published_version_for_submission(s, fid, v1_id)
        assert exact_v1.version_no == 1 and exact_v1.immutable is True

    # Audit & outbox recorded.
    with tenant_session(tid, databases.app) as s:
        actions = set(s.execute(select(AuditEvent.action)).scalars())
        events = set(s.execute(select(OutboxEvent.type)).scalars())
    assert {
        "form.created",
        "form.version_updated",
        "form.published",
        "form.version_created",
    } <= actions
    assert {"form.created", "form.published"} <= events


def test_invalid_schema_publish_rolls_back_and_archive_locks_form(databases) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(databases)
    tid = _make_tenant(databases)
    builder = _principal(tid, {"form.build", "form.read"})

    with pytest.raises(ValidationFailed):
        service.create_form(ctx, builder, key="bad", title="Bad", schema={"sections": []})

    created = service.create_form(ctx, builder, key="rollback_test", title="RB", schema=SCHEMA_V1)
    fid = uuid.UUID(created["id"])
    v1_id = uuid.UUID(created["current_version_id"])

    # Corrupt draft schema directly as owner to verify publish_form validates & rolls back atomically.
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE form_version SET schema = '{}'::jsonb WHERE id = :v"),
            {"v": v1_id},
        )
    with pytest.raises(ValidationFailed):
        service.publish_form(ctx, builder, fid)

    with tenant_session(tid, databases.app) as s:
        f = s.get(Form, fid)
        v = s.get(FormVersion, v1_id)
        assert f is not None and f.status == "draft"
        assert v is not None and v.immutable is False
        pub_audits = (
            s.execute(select(AuditEvent).where(AuditEvent.action == "form.published"))
            .scalars()
            .all()
        )
        pub_outbox = (
            s.execute(select(OutboxEvent).where(OutboxEvent.type == "form.published"))
            .scalars()
            .all()
        )
        assert pub_audits == []
        assert pub_outbox == []

    # Archive blocks further edits/versioning/publishing.
    arch = service.archive_form(ctx, builder, fid)
    assert arch["status"] == "archived"
    with pytest.raises(Conflict):
        service.update_form(ctx, builder, fid, title="Nope")
    with pytest.raises(Conflict):
        service.create_new_version(ctx, builder, fid, schema=SCHEMA_V2)
    with pytest.raises(Conflict):
        service.publish_form(ctx, builder, fid)

    # Published template clones into draft; archived template cannot be cloned.
    tmpl = service.create_form(
        ctx, builder, key="tmpl_arch", title="Tmpl", is_template=True, schema=SCHEMA_V1
    )
    service.publish_form(ctx, builder, uuid.UUID(tmpl["id"]))
    cloned = service.clone_from_template(
        ctx, builder, uuid.UUID(tmpl["id"]), key="cloned_from_pub", title="Cloned"
    )
    assert cloned["status"] == "draft" and cloned["is_template"] is False
    service.archive_form(ctx, builder, uuid.UUID(tmpl["id"]))
    with pytest.raises(Conflict):
        service.clone_from_template(
            ctx, builder, uuid.UUID(tmpl["id"]), key="cloned_from_arch", title="Fail"
        )


def test_template_cloning_and_cross_tenant_rls_isolation(databases) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(databases)
    ta, tb = _make_tenant(databases), _make_tenant(databases)
    pa = _principal(ta, {"form.build", "form.read"})
    pb = _principal(tb, {"form.build", "form.read"})

    tmpl = service.create_form(
        ctx, pa, key="tmpl_kyc", title="KYC Template", is_template=True, schema=SCHEMA_V1
    )
    cloned = service.clone_from_template(
        ctx, pa, uuid.UUID(tmpl["id"]), key="kyc_2026", title="KYC 2026", audience="external"
    )
    assert cloned["is_template"] is False and cloned["audience"] == "external"

    # Tenant B cannot see or mutate Tenant A's form.
    assert service.list_forms(ctx, pb) == []
    fid = uuid.UUID(cloned["id"])
    for fn in (
        lambda: service.get_form(ctx, pb, fid),
        lambda: service.update_form(ctx, pb, fid, title="Hijack"),
        lambda: service.save_draft_version(ctx, pb, fid, schema=SCHEMA_V2),
        lambda: service.publish_form(ctx, pb, fid),
        lambda: service.archive_form(ctx, pb, fid),
    ):
        with pytest.raises(NotFound):
            fn()

    with tenant_session(tb, databases.app) as s:
        assert s.execute(text("SELECT count(*) FROM form")).scalar() == 0
        assert s.execute(text("SELECT count(*) FROM form_version")).scalar() == 0


def test_permissions_and_external_vendor_visibility(databases) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(databases)
    tid = _make_tenant(databases)
    builder = _principal(tid, {"form.build", "form.read"})
    reviewer_only = _principal(tid, {"form.read", "form.review"})
    employee = _principal(tid, {"form.read", "form.submit"})
    auditor = _principal(tid, {"form.read"})
    vendor = _principal(tid, {"form.submit"}, user_kind="external", vendor_id=uuid.uuid4())

    internal_form = service.create_form(
        ctx, builder, key="internal_only", title="Internal", audience="internal", schema=SCHEMA_V1
    )
    service.publish_form(ctx, builder, uuid.UUID(internal_form["id"]))

    ext_draft = service.create_form(
        ctx, builder, key="ext_draft", title="Ext Draft", audience="external", schema=SCHEMA_V1
    )
    ext_pub = service.create_form(
        ctx, builder, key="ext_pub", title="Ext Pub", audience="external", schema=SCHEMA_V1
    )
    service.publish_form(ctx, builder, uuid.UUID(ext_pub["id"]))

    # Reviewer-only, employee, auditor, and external vendor cannot build, update, publish, or archive.
    for actor in (reviewer_only, employee, auditor, vendor):
        with pytest.raises(Forbidden):
            service.create_form(ctx, actor, key="x1", title="X1", schema=SCHEMA_V1)
        with pytest.raises(Forbidden):
            service.update_form(ctx, actor, uuid.UUID(ext_draft["id"]), title="X1")
        with pytest.raises(Forbidden):
            service.save_draft_version(ctx, actor, uuid.UUID(ext_draft["id"]), schema=SCHEMA_V2)
        with pytest.raises(Forbidden):
            service.create_new_version(ctx, actor, uuid.UUID(ext_draft["id"]), schema=SCHEMA_V2)
        with pytest.raises(Forbidden):
            service.publish_form(ctx, actor, uuid.UUID(ext_draft["id"]))
        with pytest.raises(Forbidden):
            service.archive_form(ctx, actor, uuid.UUID(ext_draft["id"]))

    # Employee & auditor see tenant forms; external vendor sees only published external/both forms.
    assert len(service.list_forms(ctx, employee)) == 3
    assert len(service.list_forms(ctx, auditor)) == 3
    assert [f["key"] for f in service.list_forms(ctx, vendor)] == ["ext_pub"]

    with pytest.raises(NotFound):
        service.get_form(ctx, vendor, uuid.UUID(internal_form["id"]))
    with pytest.raises(NotFound):
        service.get_form(ctx, vendor, uuid.UUID(ext_draft["id"]))


def test_concurrent_publish_and_submission_version_isolation(databases) -> None:  # type: ignore[no-untyped-def]
    ctx = _ctx(databases)
    ta, tb = _make_tenant(databases), _make_tenant(databases)
    pa = _principal(ta, {"form.build", "form.read"})

    f1 = service.create_form(ctx, pa, key="conc_form", title="Concurrent", schema=SCHEMA_V1)
    f1_id = uuid.UUID(f1["id"])
    f1_v1_id = uuid.UUID(f1["current_version_id"])

    barrier = threading.Barrier(2)

    def _publish_once() -> str:
        barrier.wait(timeout=10)
        try:
            service.publish_form(ctx, pa, f1_id)
            return "ok"
        except Conflict:
            return "conflict"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: _publish_once(), range(2)))

    assert sorted(results) == ["conflict", "ok"]

    with tenant_session(ta, databases.app) as s:
        form_row = s.get(Form, f1_id)
        assert form_row is not None
        assert form_row.status == "published"
        assert form_row.current_version_id == f1_v1_id
        assert form_row.current_version_no == 1
        pub_audits = (
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.action == "form.published", AuditEvent.resource_id == f1_id
                )
            )
            .scalars()
            .all()
        )
        pub_outbox = (
            s.execute(select(OutboxEvent).where(OutboxEvent.type == "form.published"))
            .scalars()
            .all()
        )
        assert len(pub_audits) == 1
        assert len(pub_outbox) == 1

    # Non-existent version on same form cannot be published; v2 can be created & published while v1 stays exact.
    with pytest.raises(NotFound):
        service.publish_form(ctx, pa, f1_id, version_no=99)

    v2 = service.create_new_version(ctx, pa, f1_id, schema=SCHEMA_V2)
    service.publish_form(ctx, pa, f1_id, version_no=v2["version_no"])

    f2 = service.create_form(ctx, pa, key="other_form", title="Other", schema=SCHEMA_V1)
    f2_id = uuid.UUID(f2["id"])
    service.publish_form(ctx, pa, f2_id)
    f2_v1_id = uuid.UUID(f2["current_version_id"])

    with tenant_session(ta, databases.app) as s:
        # Exact published v1 of f1 remains retrievable even after v2 is published.
        got_v1 = service.get_published_version_for_submission(s, f1_id, f1_v1_id)
        assert got_v1.id == f1_v1_id and got_v1.immutable is True
        # Version belonging to a different form in same tenant is rejected.
        with pytest.raises(ValidationFailed):
            service.get_published_version_for_submission(s, f1_id, f2_v1_id)

    # Version belonging to another tenant is rejected by RLS.
    with tenant_session(tb, databases.app) as sb, pytest.raises(ValidationFailed):
        service.get_published_version_for_submission(sb, f1_id, f1_v1_id)
