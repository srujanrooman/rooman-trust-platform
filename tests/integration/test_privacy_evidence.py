"""Integration tests for Step 19 Checkpoint 4.8 Evidence Management (PostgreSQL, storage, scan, RLS)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select, text
from trust.modules.privacy_compliance.controls import create_control
from trust.modules.privacy_compliance.evidence import (
    get_evidence,
    list_evidence,
    register_evidence,
    verify_evidence,
)
from trust.modules.privacy_compliance.models import EvidenceItem, PrivacyRequest
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound
from trust.shared.files import ScanVerdict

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


class _RejectScanner:
    def scan(self, _data: bytes, _content_type: str) -> ScanVerdict:
        return ScanVerdict(clean=False, detail="malware_detected")


class _BrokenScanner:
    def scan(self, _data: bytes, _content_type: str) -> Any:
        return "not-a-verdict"


def test_evidence_upload_scan_quarantine_verify_permissions_and_rls(
    api, databases
) -> None:  # type: ignore[no-untyped-def]
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    tenant_b = _seed_tenant(databases.owner)

    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset(
            {"privacy.read", "privacy.evidence.manage", "privacy.request.manage"}
        ),
    )
    # tenant_admin has privacy.read + privacy.request.manage, NOT privacy.evidence.manage.
    tenant_admin_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.request.manage"}),
    )
    ai_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.evidence.manage"}),
        kind="ai",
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

    control_a = create_control(
        ctx,
        co_a,
        control_code="GDPR-32",
        framework="GDPR",
        title="Security of Processing",
        description="Encryption and scanning",
    )
    control_a_id = uuid.UUID(control_a["id"])

    # Seed a DSAR in Tenant A to test DSAR-linked evidence permissions.
    dsar_a_id = uuid.uuid4()
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        now = datetime.now(UTC)
        s.add(
            PrivacyRequest(
                id=dsar_a_id,
                tenant_id=tenant_a,
                request_number="DSAR-EV-1",
                kind="access",
                subject_ref="subject:sub-1",
                status="received",
                legal_hold_blocked=False,
                blocking_hold_ids=[],
                created_by=co_a.user_id,
                created_at=now,
                updated_at=now,
            )
        )

    # External principal denied; tenant_admin denied for control evidence, allowed for DSAR evidence.
    with pytest.raises(Forbidden):
        register_evidence(
            ctx,
            external_a,
            title="Ext",
            evidence_type="system_attestation",
            control_id=control_a_id,
        )
    with pytest.raises(Forbidden):
        register_evidence(
            ctx,
            tenant_admin_a,
            title="Admin Control Ev",
            evidence_type="system_attestation",
            control_id=control_a_id,
        )
    dsar_ev = register_evidence(
        ctx,
        tenant_admin_a,
        title="DSAR Export Log",
        evidence_type="system_attestation",
        privacy_request_id=dsar_a_id,
    )
    assert dsar_ev["privacy_request_id"] == str(dsar_a_id)
    assert dsar_ev["scan_status"] == "not_applicable"

    # Cross-tenant or missing parent control fails with NotFound and cleans up uploaded object.
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    before_objs = set(ctx.objects.objects.keys())  # type: ignore[attr-defined]
    with pytest.raises(NotFound):
        register_evidence(
            ctx,
            co_b,
            title="Cross tenant control",
            evidence_type="uploaded_file",
            control_id=control_a_id,
            file_name="proof.pdf",
            data=pdf_bytes,
        )
    assert set(ctx.objects.objects.keys()) == before_objs  # type: ignore[attr-defined]

    # Rejected scan -> scan_status='rejected', cannot be verified.
    rejected_ev = register_evidence(
        ctx,
        co_a,
        title="Infected PDF",
        evidence_type="uploaded_file",
        control_id=control_a_id,
        file_name="bad.pdf",
        data=pdf_bytes,
        scanner=_RejectScanner(),
    )
    assert rejected_ev["scan_status"] == "rejected"
    with pytest.raises(Conflict):
        verify_evidence(ctx, co_a, evidence_id=uuid.UUID(rejected_ev["id"]))

    # Broken scanner -> scan_status='quarantined', cannot be verified.
    quarantined_ev = register_evidence(
        ctx,
        co_a,
        title="Quarantined PDF",
        evidence_type="uploaded_file",
        control_id=control_a_id,
        file_name="q.pdf",
        data=pdf_bytes,
        scanner=_BrokenScanner(),
    )
    assert quarantined_ev["scan_status"] == "quarantined"
    with pytest.raises(Conflict):
        verify_evidence(ctx, co_a, evidence_id=uuid.UUID(quarantined_ev["id"]))

    # Clean PDF upload -> released bucket, clean scan_status.
    clean_ev = register_evidence(
        ctx,
        co_a,
        title="SOC2 Report",
        evidence_type="uploaded_file",
        control_id=control_a_id,
        file_name="soc2.pdf",
        data=pdf_bytes,
    )
    clean_ev_id = uuid.UUID(clean_ev["id"])
    assert clean_ev["scan_status"] == "clean"
    assert clean_ev["status"] == "collected"

    # AI principal and tenant_admin cannot verify (HUMAN_ONLY + privacy.evidence.manage).
    with pytest.raises(Forbidden):
        verify_evidence(ctx, ai_a, evidence_id=clean_ev_id)
    with pytest.raises(Forbidden):
        verify_evidence(ctx, tenant_admin_a, evidence_id=clean_ev_id)

    # Human compliance_officer verifies clean evidence.
    verified = verify_evidence(
        ctx, co_a, evidence_id=clean_ev_id, verification_notes="Reviewed PDF"
    )
    assert verified["status"] == "verified"
    assert verified["verified_by"] == str(co_a.user_id)

    # Re-verifying fails with Conflict (409).
    with pytest.raises(Conflict):
        verify_evidence(ctx, co_a, evidence_id=clean_ev_id)

    # Tenant B RLS isolation.
    assert list_evidence(ctx, co_b) == []
    with pytest.raises(NotFound):
        get_evidence(ctx, co_b, evidence_id=clean_ev_id)
    with pytest.raises(NotFound):
        verify_evidence(ctx, co_b, evidence_id=clean_ev_id)

    # PII-free AuditEvents and DB rows verified.
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        audits = list(
            s.execute(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_a,
                    AuditEvent.resource_kind == "evidence_item",
                )
            ).scalars()
        )
        assert {a.action for a in audits} == {
            "authz.denied",
            "privacy.evidence.register",
            "privacy.evidence.verify",
        }
        for row in audits:
            assert "storage_key" not in row.event_metadata
            assert "verification_notes" not in row.event_metadata
        assert len(list(s.execute(select(EvidenceItem.id)).scalars())) == 4


class _RaisingScanner:
    def scan(self, _data: bytes, _content_type: str) -> Any:
        raise RuntimeError("scanner_backend_down")


def test_evidence_scanner_exception_sha256_mismatch_and_rollback_cleanup(
    api, databases, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:  # type: ignore[no-untyped-def]
    ctx: PlatformContext = api.client.app.state.ctx
    tenant_a = _seed_tenant(databases.owner)
    co_a = _make_principal(
        tenant_id=tenant_a,
        user_id=uuid.uuid4(),
        permissions=frozenset({"privacy.read", "privacy.evidence.manage"}),
    )
    control_a = create_control(
        ctx,
        co_a,
        control_code="GDPR-32-SEC",
        framework="GDPR",
        title="Integrity",
        description="Hash and cleanup checks",
    )
    control_a_id = uuid.UUID(control_a["id"])
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"

    # 1. Parent validation runs BEFORE storage upload (put is never called on missing parent).
    put_calls: list[tuple[str, str]] = []
    orig_put = ctx.objects.put

    def _spy_put(bucket: str, key: str, data: bytes) -> None:
        put_calls.append((bucket, key))
        orig_put(bucket, key, data)

    monkeypatch.setattr(ctx.objects, "put", _spy_put)
    with pytest.raises(NotFound):
        register_evidence(
            ctx,
            co_a,
            title="Missing control",
            evidence_type="uploaded_file",
            control_id=uuid.uuid4(),
            file_name="proof.pdf",
            data=pdf_bytes,
        )
    assert put_calls == []

    # 2. Scanner exception cleans up quarantine, does not promote to released, and persists no row.
    with pytest.raises(RuntimeError, match="scanner_backend_down"):
        register_evidence(
            ctx,
            co_a,
            title="Scanner crash",
            evidence_type="uploaded_file",
            control_id=control_a_id,
            file_name="crash.pdf",
            data=pdf_bytes,
            scanner=_RaisingScanner(),
        )
    assert ctx.objects.objects == {}  # type: ignore[attr-defined]
    assert list_evidence(ctx, co_a, control_id=control_a_id) == []

    # 3. Released-object SHA-256 mismatch prevents verification.
    clean_ev = register_evidence(
        ctx,
        co_a,
        title="Tampered Released Object",
        evidence_type="uploaded_file",
        control_id=control_a_id,
        file_name="tamper.pdf",
        data=pdf_bytes,
    )
    clean_ev_id = uuid.UUID(clean_ev["id"])
    with tenant_session(tenant_a, databases.app, co_a.user_id) as s:
        row = s.get(EvidenceItem, clean_ev_id)
        assert row is not None and row.storage_key is not None
        storage_key = row.storage_key
    ctx.objects.objects[(ctx.objects.released, storage_key)] = b"tampered-bytes"  # type: ignore[attr-defined]
    with pytest.raises(Conflict, match="integrity"):
        verify_evidence(ctx, co_a, evidence_id=clean_ev_id)
    assert get_evidence(ctx, co_a, evidence_id=clean_ev_id)["status"] == "collected"

    # 4. DB failure after released-object promotion cleans up released object and rolls back DB.
    import trust.modules.privacy_compliance.evidence as ev_mod

    def _boom_emit(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("audit_write_failed")

    monkeypatch.setattr(ev_mod, "emit_privacy_event", _boom_emit)
    with pytest.raises(RuntimeError, match="audit_write_failed"):
        register_evidence(
            ctx,
            co_a,
            title="DB rollback after promotion",
            evidence_type="uploaded_file",
            control_id=control_a_id,
            file_name="rollback.pdf",
            data=pdf_bytes,
        )
    # Only the earlier clean_ev object should remain in objects.
    assert set(ctx.objects.objects.keys()) == {(ctx.objects.released, storage_key)}  # type: ignore[attr-defined]
    assert len(list_evidence(ctx, co_a, control_id=control_a_id)) == 1

    # 5. Cleanup failure during rollback logs warning without hiding original exception.
    warn_calls: list[tuple[Any, ...]] = []
    orig_warn = ev_mod.log.warning

    def _spy_warn(*args: Any, **kwargs: Any) -> None:
        warn_calls.append(args)
        orig_warn(*args, **kwargs)

    monkeypatch.setattr(ev_mod.log, "warning", _spy_warn)

    def _broken_delete(_bucket: str, _key: str) -> None:
        raise OSError("s3_delete_down")

    monkeypatch.setattr(ctx.objects, "delete", _broken_delete)
    with pytest.raises(RuntimeError, match="audit_write_failed"):
        register_evidence(
            ctx,
            co_a,
            title="Cleanup failure",
            evidence_type="uploaded_file",
            control_id=control_a_id,
            file_name="cleanup-fail.pdf",
            data=pdf_bytes,
        )
    assert any("evidence_storage_cleanup_failed" in str(args[0]) for args in warn_calls)
