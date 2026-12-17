"""Idempotent, tenant-isolated SME demo data seeder (non-production only).

Usage (from repository root):
    $env:TRUST_DEMO_PASSWORD = "<strong-demo-password>"
    .venv/Scripts/python scripts/seed_demo_data.py

Requires TRUST_DEMO_PASSWORD to be explicitly supplied.
Refuses to run unless TRUST_ENV is 'development' or 'test'.
"""

from __future__ import annotations

import os
import sys
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import select

from trust.api.ai_wiring import build_ai_gateway
from trust.modules.contracts import service as contracts_svc
from trust.modules.contracts import templates as contract_templates_svc
from trust.modules.contracts.models import (
    Contract,
    ContractTemplate,
    VendorEligibilityCache,
)
from trust.modules.forms import service as forms_svc
from trust.modules.forms import submissions as form_subs
from trust.modules.forms.models import Form, FormSubmission
from trust.modules.privacy_compliance import controls as privacy_controls
from trust.modules.privacy_compliance import dsar as privacy_dsar
from trust.modules.privacy_compliance import holds as privacy_holds
from trust.modules.privacy_compliance import inventory as privacy_inventory
from trust.modules.privacy_compliance import retention as privacy_retention
from trust.modules.privacy_compliance.models import (
    ComplianceControl,
    LegalHold,
    PrivacyRequest,
    ProcessingRecord,
    RetentionRule,
)
from trust.modules.trust_ai.models import AiJob
from trust.modules.vault import service as vault_svc
from trust.modules.vault.models import VaultItem
from trust.modules.vendors import service as vendors_svc
from trust.modules.vendors.models import Vendor
from trust.platform.authorization.models import MembershipRole, Role, RolePermission
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext, build_context
from trust.platform.identity.models import AppUser
from trust.platform.identity.passwords import hash_password
from trust.platform.tenancy import service as tenancy_svc
from trust.platform.tenancy.models import Membership
from trust.shared.db import tenant_session, unscoped_session, user_session
from trust.shared.settings import get_settings

_ALLOWED_DEMO_ENVS: frozenset[str] = frozenset({"development", "test"})


@dataclass(frozen=True)
class DemoTenantSpec:
    slug_hint: str
    org_name: str
    admin_email: str
    admin_name: str
    vendor_name: str
    vendor_email: str
    vendor_country: str
    vendor_category: str
    contract_title: str
    template_name: str
    form_key: str
    form_title: str
    vault_name: str
    vault_secret: str
    dsar_number: str
    control_code: str
    hold_code: str
    retention_key: str
    inventory_key: str


DEMO_TENANTS: tuple[DemoTenantSpec, ...] = (
    DemoTenantSpec(
        slug_hint="acme-healthcare-india",
        org_name="Acme Healthcare India",
        admin_email="admin@acme-demo.example.com",
        admin_name="Aarav Mehta",
        vendor_name="MedCloud Hosting Pvt Ltd",
        vendor_email="security@medcloud-demo.example.com",
        vendor_country="IN",
        vendor_category="cloud_infrastructure",
        contract_title="MedCloud Annual Cloud MSA",
        template_name="SME Supplier MSA",
        form_key="acme-vendor-dpdp-kyc",
        form_title="Vendor Security & DPDP Questionnaire",
        vault_name="MedCloud SFTP API Key",
        vault_secret="demo-acme-sftp-key-placeholder",  # noqa: S106
        dsar_number="DSAR-ACME-001",
        control_code="DPDP-CTRL-01",
        hold_code="HOLD-ACME-01",
        retention_key="RET-ACME-VENDOR-7Y",
        inventory_key="PROC-ACME-VENDOR-ONBOARD",
    ),
    DemoTenantSpec(
        slug_hint="bharat-fintech-solutions",
        org_name="Bharat FinTech Solutions",
        admin_email="admin@bharat-demo.example.com",
        admin_name="Priya Nair",
        vendor_name="PayGrid Clearing Services",
        vendor_email="compliance@paygrid-demo.example.com",
        vendor_country="IN",
        vendor_category="payment_processor",
        contract_title="PayGrid Settlement SLA",
        template_name="FinTech Settlement SLA",
        form_key="bharat-vendor-rbi-kyc",
        form_title="FinTech Vendor Risk Assessment",
        vault_name="PayGrid Webhook Secret",
        vault_secret="demo-bharat-webhook-placeholder",  # noqa: S106
        dsar_number="DSAR-BHARAT-001",
        control_code="FIN-CTRL-01",
        hold_code="HOLD-BHARAT-01",
        retention_key="RET-BHARAT-TX-10Y",
        inventory_key="PROC-BHARAT-SETTLEMENT",
    ),
)


def _ensure_tenant_admin(
    ctx: PlatformContext,
    *,
    org_name: str,
    admin_email: str,
    admin_name: str,
    password: str,
) -> tuple[uuid.UUID, Principal]:
    with unscoped_session(ctx.engine) as s:
        existing_user = s.execute(
            select(AppUser).where(AppUser.email == admin_email.lower())
        ).scalar_one_or_none()

    if existing_user is None:
        tenancy_svc.register_organization(
            ctx,
            email=admin_email,
            password=password,
            display_name=admin_name,
            organization_name=org_name,
            correlation_id="demo-seed",
        )

    with unscoped_session(ctx.engine) as s:
        user = s.execute(select(AppUser).where(AppUser.email == admin_email.lower())).scalar_one()
        if not user.email_verified:
            user.email_verified = True
        user_id = user.id
    with user_session(user_id, ctx.engine) as s:
        membership_id, tenant_id = s.execute(
            select(Membership.id, Membership.tenant_id).where(Membership.user_id == user_id)
        ).one()

    with tenant_session(tenant_id, ctx.engine, user_id) as s:
        role_ids = list(
            s.execute(
                select(MembershipRole.role_id).where(MembershipRole.membership_id == membership_id)
            ).scalars()
        )
        perms = frozenset(
            s.execute(
                select(RolePermission.permission_key).where(RolePermission.role_id.in_(role_ids))
            ).scalars()
        )

    principal = Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        session_id=uuid.uuid4(),
        membership_id=membership_id,
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=perms,
        is_platform_admin=False,
        correlation_id="demo-seed",
    )
    return tenant_id, principal


def _ensure_secondary_user(
    ctx: PlatformContext,
    *,
    tenant_id: uuid.UUID,
    email: str,
    display_name: str,
    role_key: str,
    password: str,
) -> Principal:
    norm_email = email.lower()
    with unscoped_session(ctx.engine) as s:
        user_id = s.execute(
            select(AppUser.id).where(AppUser.email == norm_email)
        ).scalar_one_or_none()
        if user_id is None:
            user = AppUser(
                email=norm_email,
                display_name=display_name,
                password_hash=hash_password(password),
                email_verified=True,
                is_platform_admin=False,
            )
            s.add(user)
            s.flush()
            user_id = user.id

    with tenant_session(tenant_id, ctx.engine, user_id) as s:
        membership_id = s.execute(
            select(Membership.id).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user_id,
            )
        ).scalar_one_or_none()
        if membership_id is None:
            membership = Membership(tenant_id=tenant_id, user_id=user_id, status="active")
            s.add(membership)
            s.flush()
            membership_id = membership.id

        role_id = s.execute(
            select(Role.id).where(Role.tenant_id.is_(None), Role.key == role_key)
        ).scalar_one()
        link = s.execute(
            select(MembershipRole.role_id).where(
                MembershipRole.membership_id == membership_id,
                MembershipRole.role_id == role_id,
            )
        ).scalar_one_or_none()
        if link is None:
            s.add(MembershipRole(tenant_id=tenant_id, membership_id=membership_id, role_id=role_id))
            s.flush()
        role_ids = list(
            s.execute(
                select(MembershipRole.role_id).where(MembershipRole.membership_id == membership_id)
            ).scalars()
        )
        perms = frozenset(
            s.execute(
                select(RolePermission.permission_key).where(RolePermission.role_id.in_(role_ids))
            ).scalars()
        )
    return Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        session_id=uuid.uuid4(),
        membership_id=membership_id,
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=perms,
        is_platform_admin=False,
        correlation_id="demo-seed",
    )


def _seed_tenant(
    ctx: PlatformContext,
    spec: DemoTenantSpec,
    *,
    password: str,
) -> dict[str, Any]:
    tenant_id, admin_p = _ensure_tenant_admin(
        ctx,
        org_name=spec.org_name,
        admin_email=spec.admin_email,
        admin_name=spec.admin_name,
        password=password,
    )

    # Secondary compliance officer user (idempotent)
    compliance_p = _ensure_secondary_user(
        ctx,
        tenant_id=tenant_id,
        email=f"compliance@{spec.slug_hint}.example.com",
        display_name=f"{spec.org_name} Compliance Officer",
        role_key="compliance_officer",
        password=password,
    )

    # 1. Vendor (active)
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        vendor_id = s.execute(
            select(Vendor.id).where(Vendor.legal_name == spec.vendor_name)
        ).scalar_one_or_none()
    if vendor_id is None:
        v_view = vendors_svc.create_vendor(
            ctx,
            admin_p,
            vendors_svc.VendorInput(
                legal_name=spec.vendor_name,
                display_name=spec.vendor_name,
                category=spec.vendor_category,
                country=spec.vendor_country,
                contact_name=f"{spec.vendor_name} Security",
                contact_email=spec.vendor_email,
                contact_phone="+91-80-6945-1000",
            ),
        )
        vendor_id = uuid.UUID(str(v_view["id"]))
        with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
            v = s.execute(select(Vendor).where(Vendor.id == vendor_id)).scalar_one()
            v.status = "active"
            v.risk_tier = "low"
            v.status_reason = "Demo approved"
            v.decided_by = admin_p.user_id
            v.decided_at = datetime.now(UTC)
            elig = s.execute(
                select(VendorEligibilityCache).where(VendorEligibilityCache.vendor_id == vendor_id)
            ).scalar_one_or_none()
            if elig is None:
                s.add(
                    VendorEligibilityCache(
                        tenant_id=tenant_id,
                        vendor_id=vendor_id,
                        vendor_status="active",
                    )
                )
            else:
                elig.vendor_status = "active"

    # 2. Contract Template + Contract
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        tmpl_id = s.execute(
            select(ContractTemplate.id).where(ContractTemplate.name == spec.template_name)
        ).scalar_one_or_none()
    if tmpl_id is None:
        t_view = contract_templates_svc.create_template(
            ctx,
            admin_p,
            name=spec.template_name,
            contract_type="msa",
            body_template="Master Services Agreement for {{title}}. Effective {{start_on}}.",
            description="Standard SME template",
        )
        tmpl_id = uuid.UUID(str(t_view["id"]))
        contract_templates_svc.transition_template(ctx, admin_p, tmpl_id, "approve")

    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        contract_id = s.execute(
            select(Contract.id).where(Contract.title == spec.contract_title)
        ).scalar_one_or_none()
    if contract_id is None:
        c_view = contracts_svc.create_contract(
            ctx,
            admin_p,
            contracts_svc.ContractCreateInput(
                vendor_id=vendor_id,
                title=spec.contract_title,
                contract_type="msa",
                template_id=tmpl_id,
                value_amount=Decimal("1200000.00"),
                value_currency="INR",
                start_on=date(2026, 1, 1),
                end_on=date(2026, 12, 31),
                parties=(
                    contracts_svc.PartyInput(
                        party_kind="vendor",
                        name=f"{spec.vendor_name} Signatory",
                        email=spec.vendor_email,
                        role_label="Authorized Signatory",
                    ),
                ),
            ),
        )
        contract_id = uuid.UUID(str(c_view["id"]))

    # 3. Forms + Published Version + Submission
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        form_id = s.execute(select(Form.id).where(Form.key == spec.form_key)).scalar_one_or_none()
    if form_id is None:
        f_view = forms_svc.create_form(
            ctx,
            admin_p,
            key=spec.form_key,
            title=spec.form_title,
            category="security",
            audience="both",
            schema={
                "sections": [
                    {
                        "key": "overview",
                        "title": "Security Overview",
                        "fields": [
                            {
                                "key": "soc2_status",
                                "label": "SOC 2 Certification Status",
                                "type": "text",
                                "required": True,
                            }
                        ],
                    }
                ]
            },
        )
        form_id = uuid.UUID(str(f_view["id"]))
        forms_svc.publish_form(ctx, admin_p, form_id)

    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        sub_id = s.execute(
            select(FormSubmission.id).where(FormSubmission.form_id == form_id).limit(1)
        ).scalar_one_or_none()
    if sub_id is None:
        form_subs.create_submission(
            ctx,
            admin_p,
            form_id,
            answers={"soc2_status": "ISO 27001 & SOC 2 Type II certified"},
            vendor_id=vendor_id,
        )

    # 4. Vault Item (envelope-encrypted)
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        vault_id = s.execute(
            select(VaultItem.id).where(VaultItem.name == spec.vault_name)
        ).scalar_one_or_none()
    if vault_id is None:
        vault_svc.create_item(
            ctx,
            admin_p,
            kind="api_key",
            name=spec.vault_name,
            secret_value=spec.vault_secret,
            description=f"Demo integration credential for {spec.vendor_name}",
            tags=["demo", "integration"],
        )

    # 5. Trust AI Job (idempotent via idempotency_key)
    ai_key = f"demo-{spec.slug_hint}-contract-summary"
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        ai_row = s.execute(
            select(AiJob.id).where(AiJob.idempotency_key == ai_key)
        ).scalar_one_or_none()
    if ai_row is None:
        gateway = build_ai_gateway(ctx.engine)
        gateway.submit_job(
            ctx,
            admin_p,
            task_key="contract_summary",
            subject_module="contracts",
            subject_id=contract_id,
            source_document_ids=[],
            idempotency_key=ai_key,
            data_classification="internal",
        )

    # 6. Privacy & Compliance (DSAR, Control, Legal Hold, Retention Rule, Inventory)
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        has_dsar = (
            s.execute(
                select(PrivacyRequest.id).where(PrivacyRequest.request_number == spec.dsar_number)
            ).scalar_one_or_none()
            is not None
        )
        has_ctrl = (
            s.execute(
                select(ComplianceControl.id).where(
                    ComplianceControl.control_code == spec.control_code
                )
            ).scalar_one_or_none()
            is not None
        )
        has_hold = (
            s.execute(
                select(LegalHold.id).where(LegalHold.hold_code == spec.hold_code)
            ).scalar_one_or_none()
            is not None
        )
        has_ret = (
            s.execute(
                select(RetentionRule.id).where(RetentionRule.rule_key == spec.retention_key)
            ).scalar_one_or_none()
            is not None
        )
        has_inv = (
            s.execute(
                select(ProcessingRecord.id).where(ProcessingRecord.record_key == spec.inventory_key)
            ).scalar_one_or_none()
            is not None
        )

    if not has_dsar:
        privacy_dsar.create_privacy_request(
            ctx,
            compliance_p,
            request_number=spec.dsar_number,
            kind="access",
            subject_ref=f"subject:{spec.slug_hint}-001",
            subject_email=f"subject@{spec.slug_hint}.example.com",
            requester_name="Demo Data Principal",
            due_at=datetime(2027, 1, 15, tzinfo=UTC),
        )
    if not has_ctrl:
        privacy_controls.create_control(
            ctx,
            compliance_p,
            control_code=spec.control_code,
            framework="DPDP",
            title="Vendor Data Processing Safeguards",
            description="Ensure vendor contracts include DPDP processing obligations.",
            owner_user_id=compliance_p.user_id,
        )
    if not has_hold:
        privacy_holds.place_legal_hold(
            ctx,
            compliance_p,
            hold_code=spec.hold_code,
            scope_module="contracts",
            scope_subject_id=contract_id,
            reason_code="audit_preservation",
            reason="Preserving contract evidence for annual SME compliance review.",
        )
    if not has_ret:
        privacy_retention.create_retention_rule(
            ctx,
            compliance_p,
            rule_key=spec.retention_key,
            module_scope="vendors",
            data_class="vendor_onboarding_records",
            anchor_event="vendor_offboarded",
            retention_days=2555,
            action="archive",
        )
    if not has_inv:
        privacy_inventory.create_processing_record(
            ctx,
            compliance_p,
            record_key=spec.inventory_key,
            name="Vendor Onboarding & Compliance Review",
            purpose="Evaluate vendor security and statutory compliance.",
            lawful_basis="legitimate_interests",
            data_categories=["business_contact", "tax_identifier_last4"],
            data_subjects=["vendor_representatives"],
            data_classification="internal",
            owner_department="Procurement & Legal",
        )

    if spec.slug_hint == "acme-healthcare-india":
        repo_root = str(Path(__file__).resolve().parents[1])
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        from scripts.acme_demo_data import expand_acme_healthcare_india

        expand_acme_healthcare_india(
            ctx,
            tenant_id=tenant_id,
            admin_p=admin_p,
            compliance_p=compliance_p,
            password=password,
            ensure_secondary_user=_ensure_secondary_user,
        )

    return {
        "tenant_id": str(tenant_id),
        "org_name": spec.org_name,
        "admin_email": spec.admin_email,
    }


def _require_non_production_env(settings: Any) -> None:
    env = getattr(settings, "env", None)
    if env not in _ALLOWED_DEMO_ENVS:
        raise RuntimeError(
            f"Refusing to insert demo data in environment {env!r}; "
            "only 'development' or 'test' is permitted."
        )


def seed_demo_data(ctx: PlatformContext, *, password: str | None = None) -> list[dict[str, Any]]:
    """Seed two strictly isolated SME demo tenants idempotently (non-production only)."""
    _require_non_production_env(ctx.settings)
    demo_pw = (
        password if password is not None else os.environ.get("TRUST_DEMO_PASSWORD", "")
    ).strip()
    if not demo_pw:
        raise RuntimeError(
            "TRUST_DEMO_PASSWORD must be explicitly supplied (non-empty) to seed demo data."
        )
    return [_seed_tenant(ctx, spec, password=demo_pw) for spec in DEMO_TENANTS]


def main() -> int:
    settings = get_settings()
    try:
        _require_non_production_env(settings)
        ctx = build_context(settings)
        seeded = seed_demo_data(ctx)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1
    for row in seeded:
        print(f"Seeded tenant: {row['org_name']} ({row['tenant_id']}) -> {row['admin_email']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
