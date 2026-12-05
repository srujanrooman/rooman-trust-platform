"""Integration tests for Step 19 Checkpoint 4.7 Compliance Controls (PostgreSQL, RLS, audit)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select, text
from trust.modules.privacy_compliance.controls import (
    create_control,
    get_control,
    list_controls,
    update_control,
)
from trust.modules.privacy_compliance.models import ComplianceControl
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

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


def test_compliance_controls_lifecycle_permissions_rls_filters_and_audit(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    tenant_b = _seed_tenant(databases.owner)

    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.evidence.manage"}),
    )
    reader_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read"}),
    )
    # tenant_admin lacks privacy.evidence.manage.
    tenant_admin_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.request.manage"}),
    )
    external_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.evidence.manage"}),
        user_kind="external",
    )
    co_b = _make_principal(
        tenant_id=tenant_b,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.evidence.manage"}),
    )

    for denied in (external_a, reader_a, tenant_admin_a):
        with pytest.raises(Forbidden):
            create_control(
                ctx,
                denied,
                control_code="DENIED-1",
                framework="GDPR",
                title="Denied",
                description="Denied",
            )
    with pytest.raises(Forbidden):
        list_controls(ctx, external_a)

    c1 = create_control(
        ctx,
        co_a,
        control_code="GDPR-30",
        framework="GDPR",
        title="RoPA Maintenance",
        description="Maintain processing inventory",
        owner_user_id=co_a.user_id,
        status="in_progress",
    )
    c1_id = uuid.UUID(c1["id"])
    assert c1["status"] == "in_progress"

    # Duplicate control_code in same tenant -> Conflict (409).
    with pytest.raises(Conflict):
        create_control(
            ctx,
            co_a,
            control_code="GDPR-30",
            framework="GDPR",
            title="Duplicate",
            description="Duplicate",
        )

    c2 = create_control(
        ctx,
        co_a,
        control_code="SOC2-CC6.1",
        framework="SOC2",
        title="Access Controls",
        description="Enforce RBAC",
        status="implemented",
    )
    assert c2["status"] == "implemented"

    # Filters, pagination, deterministic ordering.
    assert [c["control_code"] for c in list_controls(ctx, reader_a)] == [
        "GDPR-30",
        "SOC2-CC6.1",
    ]
    assert [
        c["control_code"] for c in list_controls(ctx, reader_a, framework="SOC2")
    ] == ["SOC2-CC6.1"]
    assert [
        c["control_code"] for c in list_controls(ctx, reader_a, status="in_progress")
    ] == ["GDPR-30"]
    assert len(list_controls(ctx, reader_a, limit=1, offset=1)) == 1
    with pytest.raises(ValidationFailed):
        list_controls(ctx, reader_a, limit=0)

    # Update mutable fields; invalid status rolls back cleanly.
    updated = update_control(
        ctx,
        co_a,
        control_id=c1_id,
        title="RoPA Maintenance v2",
        status="implemented",
    )
    assert updated["title"] == "RoPA Maintenance v2"
    assert updated["status"] == "implemented"
    assert updated["control_code"] == "GDPR-30"

    with pytest.raises(ValidationFailed):
        update_control(ctx, co_a, control_id=c1_id, status="invalid_status")
    assert get_control(ctx, reader_a, control_id=c1_id)["status"] == "implemented"

    # Tenant B isolation.
    assert list_controls(ctx, co_b) == []
    with pytest.raises(NotFound):
        get_control(ctx, co_b, control_id=c1_id)
    with pytest.raises(NotFound):
        update_control(ctx, co_b, control_id=c1_id, title="Cross-tenant")

    # PII-free AuditEvents and DB row verification.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        audits = list(
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_a,
                    AuditEvent.resource_kind == "compliance_control",
                )
            ).scalars()
        )
        assert {a.action for a in audits} == {
            "authz.denied",
            "privacy.control.create",
            "privacy.control.update",
        }
        for row in audits:
            assert "description" not in row.event_metadata
            assert "title" not in row.event_metadata
        assert len(list(s.execute(select(ComplianceControl.id)).scalars())) == 2
