"""Integration tests for Step 19 Checkpoint 4.6 Processing Inventory (PostgreSQL, RLS, audit)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import select, text
from trust.modules.privacy_compliance.inventory import (
    create_processing_record,
    get_processing_record,
    list_processing_records,
    update_processing_record,
)
from trust.modules.privacy_compliance.models import ProcessingRecord
from trust.modules.privacy_compliance.retention import create_retention_rule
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


def test_processing_inventory_lifecycle_permissions_rls_filters_and_audit(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    tenant_b = _seed_tenant(databases.owner)

    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset(
            {"privacy.read", "privacy.inventory.manage", "privacy.retention.manage"}
        ),
    )
    reader_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read"}),
    )
    # tenant_admin has privacy.read and privacy.request.manage, but NOT privacy.inventory.manage.
    tenant_admin_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.request.manage"}),
    )
    external_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.inventory.manage"}),
        user_kind="external",
    )
    co_b = _make_principal(
        tenant_id=tenant_b,
        user_id=uuid.uuid4(),
        permissions=frozenset(
            {"privacy.read", "privacy.inventory.manage", "privacy.retention.manage"}
        ),
    )

    # RBAC checks: external, reader, and tenant_admin without privacy.inventory.manage are denied.
    for denied_principal in (external_a, reader_a, tenant_admin_a):
        with pytest.raises(Forbidden):
            create_processing_record(
                ctx,
                denied_principal,
                record_key="DENIED-1",
                name="Denied",
                purpose="Denied",
                lawful_basis="contract",
                data_categories=["email"],
                data_subjects=["users"],
                data_classification="internal",
                owner_department="IT",
            )
    with pytest.raises(Forbidden):
        list_processing_records(ctx, external_a)

    # Create a retention rule in Tenant A and Tenant B.
    rule_a = create_retention_rule(
        ctx,
        co_a,
        rule_key="ROPA-RULE-A",
        module_scope="vendors",
        data_class="pii",
        anchor_event="vendor_decided",
        retention_days=365,
        action="archive",
    )
    rule_b = create_retention_rule(
        ctx,
        co_b,
        rule_key="ROPA-RULE-B",
        module_scope="vendors",
        data_class="pii",
        anchor_event="vendor_decided",
        retention_days=365,
        action="archive",
    )

    # Cross-tenant retention_rule_id fails with NotFound and rolls back cleanly.
    with pytest.raises(NotFound):
        create_processing_record(
            ctx,
            co_a,
            record_key="ROPA-X-TENANT",
            name="Cross tenant",
            purpose="Should fail",
            lawful_basis="contract",
            data_categories=["email"],
            data_subjects=["vendors"],
            data_classification="confidential",
            owner_department="Procurement",
            retention_rule_id=uuid.UUID(rule_b["id"]),
        )
    assert list_processing_records(ctx, reader_a) == []

    # Create two processing records in Tenant A.
    r1 = create_processing_record(
        ctx,
        co_a,
        record_key="ROPA-001",
        name="Vendor Due Diligence",
        purpose="Assess vendor risk and compliance",
        lawful_basis="legitimate_interests",
        lawful_basis_notes="Necessary for third-party risk management",
        data_categories=["contact_email", "business_registration"],
        data_subjects=["vendor_representatives"],
        data_classification="confidential",
        owner_department="Compliance",
        retention_rule_id=uuid.UUID(rule_a["id"]),
        status="draft",
    )
    r1_id = uuid.UUID(r1["id"])
    assert r1["status"] == "draft"
    assert r1["retention_rule_id"] == rule_a["id"]

    # Duplicate record_key in same tenant raises Conflict (409).
    with pytest.raises(Conflict):
        create_processing_record(
            ctx,
            co_a,
            record_key="ROPA-001",
            name="Duplicate",
            purpose="Duplicate",
            lawful_basis="contract",
            data_categories=["email"],
            data_subjects=["vendors"],
            data_classification="internal",
            owner_department="IT",
        )

    r2 = create_processing_record(
        ctx,
        co_a,
        record_key="ROPA-002",
        name="Security Telemetry",
        purpose="Audit access logs",
        lawful_basis="legal_obligation",
        data_categories=["ip_address"],
        data_subjects=["employees"],
        data_classification="restricted",
        owner_department="Security",
        status="active",
    )
    assert r2["status"] == "active"

    # List filters and pagination bounds.
    assert len(list_processing_records(ctx, reader_a)) == 2
    active_list = list_processing_records(ctx, reader_a, status="active")
    assert [x["record_key"] for x in active_list] == ["ROPA-002"]
    conf_list = list_processing_records(
        ctx, reader_a, data_classification="confidential"
    )
    assert [x["record_key"] for x in conf_list] == ["ROPA-001"]
    assert len(list_processing_records(ctx, reader_a, limit=1, offset=1)) == 1
    with pytest.raises(ValidationFailed):
        list_processing_records(ctx, reader_a, limit=0)

    # Update mutable fields and transition draft -> active -> retired.
    updated = update_processing_record(
        ctx,
        co_a,
        record_id=r1_id,
        name="Vendor Due Diligence v2",
        cross_border_transfer=True,
        transfer_safeguards="EU SCCs",
        status="active",
    )
    assert updated["name"] == "Vendor Due Diligence v2"
    assert updated["cross_border_transfer"] is True
    assert updated["status"] == "active"
    assert updated["record_key"] == "ROPA-001"

    # Cannot transition active -> draft (409 Conflict), and rollback preserves active state.
    with pytest.raises(Conflict):
        update_processing_record(ctx, co_a, record_id=r1_id, status="draft")
    assert get_processing_record(ctx, reader_a, record_id=r1_id)["status"] == "active"

    # Retire r1; retired records cannot be modified further.
    retired = update_processing_record(ctx, co_a, record_id=r1_id, status="retired")
    assert retired["status"] == "retired"
    with pytest.raises(Conflict):
        update_processing_record(ctx, co_a, record_id=r1_id, name="Tamper after retire")

    # Tenant B isolation.
    assert list_processing_records(ctx, co_b) == []
    with pytest.raises(NotFound):
        get_processing_record(ctx, co_b, record_id=r1_id)
    with pytest.raises(NotFound):
        update_processing_record(
            ctx, co_b, record_id=uuid.UUID(r2["id"]), name="Cross-tenant"
        )

    # Verify PII-free AuditEvents and DB row integrity.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        audits = list(
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_a,
                    AuditEvent.resource_kind == "processing_record",
                )
            ).scalars()
        )
        assert {a.action for a in audits} == {
            "authz.denied",
            "privacy.inventory.create",
            "privacy.inventory.update",
        }
        for row in audits:
            assert "purpose" not in row.event_metadata
            assert "name" not in row.event_metadata
        total_rows = list(s.execute(select(ProcessingRecord.id)).scalars())
        assert len(total_rows) == 2
