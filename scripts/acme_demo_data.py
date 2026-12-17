"""Expanded synthetic healthcare-sector demo dataset for Acme Healthcare India.

Called by `scripts/seed_demo_data.py` exclusively for the Acme Healthcare India
tenant. All records are deterministic, idempotent, tenant-isolated, and strictly
synthetic (no real PII, PHI, or secrets).
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from trust.api.ai_wiring import build_ai_gateway
from trust.modules.contracts import service as contracts_svc
from trust.modules.contracts import templates as contract_templates_svc
from trust.modules.contracts.models import (
    ClauseLibraryItem,
    Contract,
    ContractApproval,
    ContractComment,
    ContractNegotiationRound,
    ContractObligation,
    ContractTemplate,
    ContractVersion,
    SignatureRequest,
    VendorEligibilityCache,
)
from trust.modules.documents import library as doc_library
from trust.modules.documents.models import LibraryDocument
from trust.modules.forms import service as forms_svc
from trust.modules.forms import submissions as form_subs
from trust.modules.forms.models import Form, FormSubmission
from trust.modules.privacy_compliance import assessments as privacy_assessments
from trust.modules.privacy_compliance import controls as privacy_controls
from trust.modules.privacy_compliance import dsar as privacy_dsar
from trust.modules.privacy_compliance import evidence as privacy_evidence
from trust.modules.privacy_compliance import holds as privacy_holds
from trust.modules.privacy_compliance import inventory as privacy_inventory
from trust.modules.privacy_compliance import retention as privacy_retention
from trust.modules.privacy_compliance.models import (
    ComplianceControl,
    DeletionAssessment,
    EvidenceItem,
    LegalHold,
    PrivacyRequest,
    ProcessingRecord,
    RetentionRule,
)
from trust.modules.trust_ai.models import AiJob, PromptTemplate
from trust.modules.trust_ai.prompts import create_draft_template, publish_template
from trust.modules.vault import service as vault_svc
from trust.modules.vault.models import VaultItem
from trust.modules.vendors import service as vendors_svc
from trust.modules.vendors.models import Vendor
from trust.modules.workflow import service as workflow_svc
from trust.modules.workflow.models import Workflow, WorkflowTask
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session, unscoped_session

DEPARTMENTS: tuple[str, ...] = (
    "Administration",
    "Human Resources",
    "Procurement",
    "Finance",
    "Legal",
    "Compliance",
    "IT",
    "Hospital Operations",
    "Clinical Administration",
    "Diagnostics",
)

# (email_local, display_name, role_key, department)
TEAM_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("dr.kavita.rao", "Dr. Kavita Rao", "contract_approver", "Clinical Administration"),
    ("rohan.kulkarni", "Rohan Kulkarni", "procurement_manager", "Procurement"),
    ("ananya.sharma", "Ananya Sharma", "contract_approver", "Legal"),
    ("vikram.desai", "Vikram Desai", "tenant_admin", "Administration"),
    ("meera.iyer", "Meera Iyer", "compliance_officer", "Compliance"),
    ("arjun.menon", "Arjun Menon", "auditor", "Finance"),
    ("sneha.patel", "Sneha Patel", "employee", "Human Resources"),
    ("karthik.nair", "Karthik Nair", "vault_revealer", "IT"),
    ("divya.krishnan", "Divya Krishnan", "employee", "Hospital Operations"),
    ("siddharth.verma", "Siddharth Verma", "employee", "Diagnostics"),
    ("pooja.joshi", "Pooja Joshi", "procurement_manager", "Procurement"),
    ("nikhil.bose", "Nikhil Bose", "contract_approver", "Finance"),
    ("rashmi.hegde", "Rashmi Hegde", "compliance_officer", "Legal"),
    ("aditya.kapoor", "Aditya Kapoor", "employee", "IT"),
    ("nandini.iyengar", "Nandini Iyengar", "employee", "Clinical Administration"),
    ("deepak.choudhary", "Deepak Choudhary", "auditor", "Compliance"),
    ("shreya.banerjee", "Shreya Banerjee", "employee", "Human Resources"),
    ("prakash.reddy", "Prakash Reddy", "procurement_manager", "Hospital Operations"),
    ("swati.deshpande", "Swati Deshpande", "employee", "Diagnostics"),
    ("manish.tiwari", "Manish Tiwari", "vault_revealer", "IT"),
    ("lavanya.subramanian", "Lavanya Subramanian", "contract_approver", "Legal"),
    ("harsh.agarwal", "Harsh Agarwal", "employee", "Finance"),
    ("tanvi.kulkarni", "Tanvi Kulkarni", "employee", "Administration"),
    ("rajesh.pillai", "Rajesh Pillai", "employee", "Hospital Operations"),
    ("ishita.sen", "Ishita Sen", "compliance_officer", "Compliance"),
    ("varun.malhotra", "Varun Malhotra", "procurement_manager", "Procurement"),
    ("gayatri.bhat", "Gayatri Bhat", "employee", "Diagnostics"),
    ("abhishek.saxena", "Abhishek Saxena", "employee", "IT"),
    ("ritika.chatterjee", "Ritika Chatterjee", "employee", "Human Resources"),
    ("sanjay.nambiar", "Sanjay Nambiar", "auditor", "Administration"),
    ("bhavna.patwardhan", "Bhavna Patwardhan", "contract_approver", "Clinical Administration"),
    ("vivek.mishra", "Vivek Mishra", "employee", "Procurement"),
    ("archana.gokhale", "Archana Gokhale", "employee", "Finance"),
    ("tarun.khanna", "Tarun Khanna", "employee", "Legal"),
    ("pallavi.sinha", "Pallavi Sinha", "employee", "Hospital Operations"),
    ("mohit.rastogi", "Mohit Rastogi", "employee", "Diagnostics"),
)

# (legal_name, category, risk_tier, target_status)
VENDOR_SPECS: tuple[tuple[str, str, str, str], ...] = (
    ("Apollo MedTech Diagnostics Pvt Ltd", "diagnostic_lab", "low", "active"),
    ("Kaveri Biomedical Systems", "medical_equipment", "medium", "active"),
    ("Sahyadri Pharma Logistics", "pharma_supply", "low", "active"),
    ("Bengaluru HealthTech Cloud", "healthcare_it", "low", "active"),
    ("Deccan Sterile Services", "facility_management", "low", "active"),
    ("Indus MRI & Imaging Care", "medical_equipment", "medium", "active"),
    ("Narmada Pathology Network", "diagnostic_lab", "low", "active"),
    ("Vindhya Surgical Supplies", "medical_equipment", "medium", "active"),
    ("Cauvery Hospital Linen & Hygiene", "facility_management", "low", "active"),
    ("Prana Health EMR Systems", "healthcare_it", "medium", "active"),
    ("Swasthya TPA & Claims Services", "insurance_tpa", "low", "active"),
    ("Arogya BioWaste Management", "facility_management", "high", "active"),
    ("Triveni Medical Gases Pvt Ltd", "medical_equipment", "medium", "active"),
    ("Surya Clinical Staffing LLP", "hr_staffing", "low", "active"),
    ("Vaidya Legal & DPDP Advisors", "legal_advisory", "low", "active"),
    ("Kiran Lab Reagents India", "diagnostic_lab", "low", "active"),
    ("Chola Cold-Chain Pharma", "pharma_supply", "medium", "active"),
    ("Dakshin Radiology PACS", "healthcare_it", "low", "active"),
    ("Meghna Ambulance Fleet Services", "facility_management", "medium", "active"),
    ("Ganga Dialysis Consumables", "medical_equipment", "low", "active"),
    ("Shakti Hospital Catering", "facility_management", "low", "active"),
    ("Nethra Ophthalmology Devices", "medical_equipment", "medium", "active"),
    ("Pinnacle NABH Audit Consultants", "legal_advisory", "low", "active"),
    ("Vayu HVAC & Cleanroom Tech", "facility_management", "low", "active"),
    ("Jeevan Blood Bank Cold Storage", "diagnostic_lab", "high", "active"),
    ("Bharati Nurse Registry LLP", "hr_staffing", "low", "active"),
    ("Tejas Telemedicine Platform", "healthcare_it", "medium", "active"),
    ("Anand Orthopedic Implants", "medical_equipment", "medium", "active"),
    ("Kaveri Health Insurance TPA", "insurance_tpa", "low", "active"),
    ("Maruthi Biomedical Calibration", "biomedical_maintenance", "low", "active"),
    ("Sankalp Diagnostic Automation", "diagnostic_lab", "medium", "in_review"),
    ("Vyom Healthcare Analytics", "healthcare_it", "medium", "in_review"),
    ("navjeevan Oxygen Plants", "medical_equipment", "high", "in_review"),
    ("Asterisk Clinical Coding LLP", "hr_staffing", "low", "in_review"),
    ("Drishti PACS Cloud Backup", "cloud_infrastructure", "low", "submitted"),
    ("Kalyani Medical Waste Logistics", "facility_management", "medium", "submitted"),
    ("Sagar Surgical Sutures", "pharma_supply", "low", "submitted"),
    ("Pragati Lab LIS Software", "healthcare_it", "medium", "onboarding"),
    ("Uday Hospital Security Guarding", "facility_management", "low", "onboarding"),
    ("Nava Bharat Cardiac Stents", "medical_equipment", "high", "onboarding"),
    ("Ritu Clinical Trials Support", "legal_advisory", "medium", "changes_requested"),
    ("Samarth Pharmacy POS Systems", "healthcare_it", "low", "changes_requested"),
    ("Zest Legacy Catering Co", "facility_management", "high", "suspended"),
    ("Draft MedEquip Prospect", "medical_equipment", "low", "draft"),
)

# (name, contract_type, target_status, body_template)
TEMPLATE_SPECS: tuple[tuple[str, str, str, str], ...] = (
    (
        "Hospital Service Agreement",
        "service_agreement",
        "approved",
        "Hospital Service Agreement for {{title}}. Effective {{start_on}} to {{end_on}}.",
    ),
    (
        "Vendor Master Service Agreement",
        "msa",
        "approved",
        "Vendor Master Service Agreement for {{title}}. Value: {{value_currency}} {{value_amount}}.",
    ),
    (
        "Medical Equipment Maintenance Contract",
        "service_agreement",
        "approved",
        "Biomedical Equipment AMC for {{title}} with 99.5% uptime SLA. Start {{start_on}}.",
    ),
    (
        "Diagnostic Laboratory Service Agreement",
        "service_agreement",
        "approved",
        "Diagnostic Lab Referral & Testing SLA for {{title}}. Effective {{start_on}}.",
    ),
    (
        "Healthcare Software Licensing Agreement",
        "msa",
        "approved",
        "SaaS & EMR Software License Agreement for {{title}}. Effective {{start_on}}.",
    ),
    (
        "Clinical Employment Contract",
        "other",
        "approved",
        "Employment Agreement for {{title}} under Acme Healthcare India HR policy.",
    ),
    (
        "Healthcare Mutual NDA",
        "nda",
        "approved",
        "Mutual Non-Disclosure Agreement for {{title}} covering clinical & business data.",
    ),
    (
        "Facility Management Agreement",
        "supplier_agreement",
        "approved",
        "Hospital Facility & Bio-Waste Management Agreement for {{title}}.",
    ),
    (
        "DPDP Data Processing Agreement",
        "dpa",
        "approved",
        "Data Processing Addendum (DPDP Act 2023) for {{title}}.",
    ),
    (
        "Medical Consultancy Agreement",
        "sow",
        "approved",
        "Visiting Specialist & Clinical Consultancy SOW for {{title}}.",
    ),
    (
        "Telemedicine Platform SLA",
        "service_agreement",
        "approved",
        "Telemedicine Consultation Platform SLA for {{title}}.",
    ),
    (
        "Pharmacy Cold-Chain Supply Agreement",
        "supplier_agreement",
        "approved",
        "Cold-Chain Pharmaceutical Supply Agreement for {{title}}.",
    ),
    (
        "Radiology PACS Hosting SOW",
        "sow",
        "approved",
        "Statement of Work for PACS Imaging Archive: {{title}}.",
    ),
    (
        "NABH Compliance Advisory Engagement",
        "other",
        "approved",
        "NABH Accreditation & Quality Audit Consultancy for {{title}}.",
    ),
    (
        "Insurance TPA Empanelment Agreement",
        "msa",
        "approved",
        "Cashless Insurance TPA Empanelment Agreement for {{title}}.",
    ),
    (
        "Ambulance Fleet Operations Contract",
        "service_agreement",
        "approved",
        "24x7 Emergency Ambulance Fleet SLA for {{title}}.",
    ),
    (
        "Biomedical Calibration SOW",
        "sow",
        "approved",
        "Annual Calibration & Preventive Maintenance SOW for {{title}}.",
    ),
    (
        "Clinical Trial Data NDA",
        "nda",
        "draft",
        "Draft Clinical Study Confidentiality Agreement for {{title}}.",
    ),
    (
        "Legacy Vendor Purchase Order Template",
        "supplier_agreement",
        "retired",
        "Retired PO Template for {{title}}.",
    ),
    (
        "Outpatient Clinic Lease Addendum",
        "other",
        "draft",
        "Draft Clinic Operations Addendum for {{title}}.",
    ),
    (
        "Legacy Paper NDA Template",
        "nda",
        "retired",
        "Retired Legacy NDA for {{title}}.",
    ),
)

CLAUSE_SPECS: tuple[tuple[str, str, str, str], ...] = (
    (
        "acme-dpdp-safeguards",
        "DPDP Act 2023 Data Safeguards",
        "compliance",
        "Processor shall implement technical safeguards aligned with India DPDP Act 2023.",
    ),
    (
        "acme-nabh-audit-rights",
        "NABH Quality & Audit Rights",
        "compliance",
        "Acme Healthcare India may audit vendor facilities for NABH accreditation compliance.",
    ),
    (
        "acme-biomedical-uptime",
        "Biomedical 99.5% Uptime SLA",
        "sla",
        "Critical diagnostic equipment shall maintain 99.5% uptime with 4-hour response.",
    ),
    (
        "acme-clinical-confidentiality",
        "Patient & Clinical Confidentiality",
        "confidentiality",
        "All synthetic/clinical records remain strictly confidential and encrypted.",
    ),
    (
        "acme-indemnity-cap",
        "Healthcare Liability & Indemnity",
        "liability",
        "Vendor indemnifies Acme Healthcare India for regulatory penalties from breach.",
    ),
    (
        "acme-termination-convenience",
        "Termination with 60-Day Notice",
        "termination",
        "Either party may terminate with 60 days written notice.",
    ),
    (
        "acme-subprocessor-approval",
        "Sub-processor Written Approval",
        "compliance",
        "No sub-processor may be engaged without prior written approval.",
    ),
    (
        "acme-breach-notification",
        "24-Hour Security Incident Notice",
        "security",
        "Vendor shall notify Acme IT Security within 24 hours of any security incident.",
    ),
    (
        "acme-calibration-cert",
        "ISO 13485 Calibration Certification",
        "quality",
        "Vendor shall provide valid calibration certificates after every service visit.",
    ),
    (
        "acme-cold-chain-temp",
        "Cold-Chain 2-8C Monitoring",
        "operations",
        "Continuous temperature logging between 2C and 8C is mandatory during transit.",
    ),
    (
        "acme-governing-law-blr",
        "Governing Law — Bengaluru, India",
        "general",
        "Governed by the laws of India with exclusive jurisdiction in Bengaluru courts.",
    ),
    (
        "acme-auto-renewal-notice",
        "Renewal & 30-Day Opt-Out",
        "renewal",
        "Contract may renew annually unless opt-out notice is delivered 30 days prior.",
    ),
)

CONTRACT_CATEGORIES: tuple[tuple[str, str, str], ...] = (
    ("Hospital Service Agreement", "service_agreement", "Hospital Operations"),
    ("Vendor Master Service Agreement", "msa", "Procurement"),
    ("Medical Equipment Maintenance", "service_agreement", "Clinical Administration"),
    ("Laboratory Service Agreement", "service_agreement", "Diagnostics"),
    ("Software Licensing Agreement", "msa", "IT"),
    ("Employment Contract", "other", "Human Resources"),
    ("Non-Disclosure Agreement", "nda", "Legal"),
    ("Facility Management Agreement", "supplier_agreement", "Administration"),
    ("Data Processing Agreement", "dpa", "Compliance"),
    ("Consultancy Agreement", "sow", "Finance"),
)


def _seed_team_users(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    password: str,
    ensure_secondary_user: Any,
) -> list[Principal]:
    principals: list[Principal] = []
    for local, name, role_key, dept in TEAM_SPECS:
        p = ensure_secondary_user(
            ctx,
            tenant_id=tenant_id,
            email=f"{local}@acme-demo.example.com",
            display_name=f"{name} ({dept})",
            role_key=role_key,
            password=password,
        )
        principals.append(p)
    return principals


def _seed_vendors(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    admin_p: Principal,
) -> list[tuple[uuid.UUID, str, str]]:
    """Return list of (vendor_id, legal_name, status) for all Acme vendors."""
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        existing = {
            row[1]: (row[0], row[2])
            for row in s.execute(select(Vendor.id, Vendor.legal_name, Vendor.status)).all()
        }

    result: list[tuple[uuid.UUID, str, str]] = [
        (vid, name, st) for name, (vid, st) in existing.items()
    ]
    for idx, (legal_name, category, risk_tier, target_status) in enumerate(VENDOR_SPECS, start=1):
        if legal_name in existing:
            continue
        v_view = vendors_svc.create_vendor(
            ctx,
            admin_p,
            vendors_svc.VendorInput(
                legal_name=legal_name,
                display_name=legal_name,
                category=category,
                country="IN",
                contact_name=f"Vendor Liaison {idx:02d}",
                contact_email=f"vendor{idx:02d}@synthetic-partner.example.com",
                contact_phone=f"+91-80-4100-{1000 + idx:04d}",
            ),
        )
        vid = uuid.UUID(str(v_view["id"]))
        with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
            v = s.execute(select(Vendor).where(Vendor.id == vid)).scalar_one()
            v.status = target_status
            v.risk_tier = risk_tier
            v.status_reason = f"Acme demo vendor state: {target_status}"
            v.decided_by = admin_p.user_id if target_status == "active" else None
            v.decided_at = datetime.now(UTC) if target_status == "active" else None
            if target_status == "active":
                elig = s.execute(
                    select(VendorEligibilityCache).where(VendorEligibilityCache.vendor_id == vid)
                ).scalar_one_or_none()
                if elig is None:
                    s.add(
                        VendorEligibilityCache(
                            tenant_id=tenant_id,
                            vendor_id=vid,
                            vendor_status="active",
                        )
                    )
                else:
                    elig.vendor_status = "active"
        result.append((vid, legal_name, target_status))
    return result


def _seed_templates_and_clauses(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    admin_p: Principal,
) -> tuple[dict[str, uuid.UUID], list[uuid.UUID]]:
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        existing_tpls = {
            row[1]: row[0]
            for row in s.execute(select(ContractTemplate.id, ContractTemplate.name)).all()
        }
        existing_clauses = {
            row[1]: row[0]
            for row in s.execute(select(ClauseLibraryItem.id, ClauseLibraryItem.key)).all()
        }

    for name, ctype, target_status, body in TEMPLATE_SPECS:
        if name in existing_tpls:
            continue
        t_view = contract_templates_svc.create_template(
            ctx,
            admin_p,
            name=name,
            contract_type=ctype,
            description=f"Acme Healthcare India {name} template",
            body_template=body,
        )
        tid = uuid.UUID(str(t_view["id"]))
        if target_status in ("approved", "retired"):
            contract_templates_svc.transition_template(ctx, admin_p, tid, "approve")
        if target_status == "retired":
            contract_templates_svc.transition_template(ctx, admin_p, tid, "retire")
        existing_tpls[name] = tid

    for key, title, category, body in CLAUSE_SPECS:
        if key in existing_clauses:
            continue
        cl_view = contract_templates_svc.create_clause(
            ctx,
            admin_p,
            key=key,
            title=title,
            category=category,
            body=body,
        )
        cid = uuid.UUID(str(cl_view["id"]))
        contract_templates_svc.transition_clause(ctx, admin_p, cid, "approve")
        existing_clauses[key] = cid

    return existing_tpls, list(existing_clauses.values())


def _seed_contracts(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    admin_p: Principal,
    approver_p: Principal,
    active_vendors: list[tuple[uuid.UUID, str]],
    template_map: dict[str, uuid.UUID],
    clause_ids: list[uuid.UUID],
) -> list[uuid.UUID]:
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        existing_titles = {
            row[1]: row[0] for row in s.execute(select(Contract.id, Contract.title)).all()
        }
        approved_tpl_ids = list(
            s.execute(
                select(ContractTemplate.id).where(ContractTemplate.status == "approved")
            ).scalars()
        )

    # Lifecycle distribution for 109 new contracts (+1 existing = 110 total)
    lifecycle_plan: list[str] = (
        ["executed"] * 38
        + ["pending_approval"] * 14
        + ["in_review"] * 12
        + ["approved"] * 10
        + ["draft"] * 10
        + ["out_for_signature"] * 8
        + ["partially_signed"] * 4
        + ["changes_requested"] * 4
        + ["renewing"] * 3
        + ["expired"] * 3
        + ["declined"] * 2
        + ["archived"] * 1
    )
    assert len(lifecycle_plan) == 109

    contract_ids: list[uuid.UUID] = list(existing_titles.values())
    today = date(2026, 12, 16)

    for idx, target_status in enumerate(lifecycle_plan, start=1):
        cat_label, ctype, dept = CONTRACT_CATEGORIES[(idx - 1) % len(CONTRACT_CATEGORIES)]
        vendor_id, vendor_name = active_vendors[(idx - 1) % len(active_vendors)]
        title = f"{cat_label} — {vendor_name} (#{idx:03d})"
        if title in existing_titles:
            continue

        start_on = today - timedelta(days=(idx * 7) % 320)
        if target_status == "expired":
            end_on = today - timedelta(days=15 + (idx % 45))
            renewal_on = end_on - timedelta(days=30)
        elif target_status == "renewing":
            end_on = today + timedelta(days=20 + (idx % 25))
            renewal_on = today + timedelta(days=5)
        else:
            end_on = start_on + timedelta(days=365)
            renewal_on = end_on - timedelta(days=30)

        tpl_id = approved_tpl_ids[(idx - 1) % len(approved_tpl_ids)] if approved_tpl_ids else None
        selected_clauses = (clause_ids[idx % len(clause_ids)],) if clause_ids else ()
        amount = Decimal(str(150000 + (idx * 25000)))

        c_view = contracts_svc.create_contract(
            ctx,
            admin_p,
            contracts_svc.ContractCreateInput(
                vendor_id=vendor_id,
                title=title,
                contract_type=ctype,
                template_id=tpl_id,
                value_amount=amount,
                value_currency="INR",
                start_on=start_on,
                end_on=end_on,
                renewal_on=renewal_on,
                notice_days=30,
                summary=f"{cat_label} managed by {dept} for Acme Healthcare India.",
                parties=(
                    contracts_svc.PartyInput(
                        party_kind="organization",
                        name="Acme Healthcare India Signatory",
                        email="admin@acme-demo.example.com",
                        role_label="Hospital Authorized Signatory",
                    ),
                    contracts_svc.PartyInput(
                        party_kind="vendor",
                        name=f"{vendor_name} Representative",
                        email=f"signatory{idx:03d}@synthetic-partner.example.com",
                        role_label="Counterparty Signatory",
                        vendor_id=vendor_id,
                    ),
                ),
                clause_library_item_ids=selected_clauses,
            ),
        )
        cid = uuid.UUID(str(c_view["id"]))
        contract_ids.append(cid)

        with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
            c = s.execute(select(Contract).where(Contract.id == cid)).scalar_one()
            c.custom_fields = {
                "department": dept,
                "category": cat_label,
                "facility": ["Bengaluru Central", "Mysuru Clinic", "Hubballi Diagnostics"][idx % 3],
            }
            c.status = target_status
            ver = s.execute(
                select(ContractVersion).where(
                    ContractVersion.contract_id == cid, ContractVersion.version_no == 1
                )
            ).scalar_one()
            if target_status in (
                "pending_approval",
                "approved",
                "out_for_signature",
                "partially_signed",
                "executed",
                "renewing",
                "expired",
                "archived",
            ):
                ver.frozen = True

            if target_status in ("in_review", "changes_requested"):
                s.add(
                    ContractComment(
                        tenant_id=tenant_id,
                        contract_id=cid,
                        contract_version_id=ver.id,
                        author_id=approver_p.user_id,
                        body=f"Review note ({dept}): verify DPDP and indemnity clauses.",
                    )
                )
                s.add(
                    ContractNegotiationRound(
                        tenant_id=tenant_id,
                        contract_id=cid,
                        round_no=1,
                        title="Round 1 — Commercial & Compliance Review",
                        status="open" if target_status == "in_review" else "closed",
                        initiated_by=admin_p.user_id,
                        initiated_by_label="Aarav Mehta",
                        summary="Initial counterparty redline review.",
                    )
                )

            if target_status in (
                "pending_approval",
                "approved",
                "out_for_signature",
                "partially_signed",
                "executed",
                "declined",
            ):
                appr_status = (
                    "pending"
                    if target_status == "pending_approval"
                    else ("rejected" if target_status == "declined" else "approved")
                )
                s.add(
                    ContractApproval(
                        tenant_id=tenant_id,
                        contract_id=cid,
                        contract_version_id=ver.id,
                        stage_no=1,
                        stage_name="Legal & Compliance Review",
                        required_role="contract_approver",
                        status=appr_status,
                        approver_id=None if appr_status == "pending" else approver_p.user_id,
                        decided_at=None if appr_status == "pending" else datetime.now(UTC),
                        comment=f"Stage 1 {appr_status} for {dept}",
                    )
                )

            if target_status in ("out_for_signature", "partially_signed", "executed"):
                sig_status = (
                    "pending"
                    if target_status == "out_for_signature"
                    else (
                        "partially_signed" if target_status == "partially_signed" else "completed"
                    )
                )
                s.add(
                    SignatureRequest(
                        tenant_id=tenant_id,
                        contract_id=cid,
                        contract_version_id=ver.id,
                        provider="rooman_sign",
                        provider_envelope_id=f"acme-env-{cid.hex[:12]}",
                        status=sig_status,
                        signing_order="sequential",
                        initiated_by=admin_p.user_id,
                        signers=[
                            {
                                "name": "Acme Signatory",
                                "email": "admin@acme-demo.example.com",
                                "role": "organization",
                                "signed": sig_status in ("partially_signed", "completed"),
                            },
                            {
                                "name": f"{vendor_name} Signatory",
                                "email": f"signatory{idx:03d}@synthetic-partner.example.com",
                                "role": "vendor",
                                "signed": sig_status == "completed",
                            },
                        ],
                        completed_at=datetime.now(UTC) if sig_status == "completed" else None,
                    )
                )

            if target_status in ("executed", "renewing") and idx <= 45:
                ob_status = "completed" if idx % 3 == 0 else ("overdue" if idx % 5 == 0 else "open")
                ob_due = (
                    today - timedelta(days=10)
                    if ob_status == "overdue"
                    else today + timedelta(days=15 + idx)
                )
                s.add(
                    ContractObligation(
                        tenant_id=tenant_id,
                        contract_id=cid,
                        owner_id=admin_p.user_id,
                        title=f"{dept} Compliance & Deliverable Check #{idx:02d}",
                        description=f"Verify quarterly SLA / compliance deliverable for {title}.",
                        due_on=ob_due,
                        recurrence=("monthly", "quarterly", "annual", "once")[idx % 4],
                        status=ob_status,
                        completed_at=datetime.now(UTC) if ob_status == "completed" else None,
                        evidence_note="Verified by Acme Compliance"
                        if ob_status == "completed"
                        else None,
                    )
                )

    return contract_ids


def _build_form_schema(section_title: str, fields: list[dict[str, Any]]) -> dict[str, Any]:
    return {"sections": [{"key": "main", "title": section_title, "fields": fields}]}


def _seed_forms_and_submissions(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    admin_p: Principal,
    reviewer_p: Principal,
    active_vendors: list[tuple[uuid.UUID, str]],
) -> list[uuid.UUID]:
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        existing_forms = {row[0]: row[1] for row in s.execute(select(Form.key, Form.id)).all()}

    form_specs: list[tuple[str, str, str, str, list[dict[str, Any]]]] = [
        (
            "acme-patient-registration",
            "Patient Registration Form (Synthetic Demo)",
            "clinical",
            "external",
            [
                {"key": "patient_name", "label": "Full Name", "type": "text", "required": True},
                {"key": "dob", "label": "Date of Birth", "type": "date", "required": True},
                {"key": "phone", "label": "Phone Number", "type": "phone", "required": True},
                {"key": "email", "label": "Email", "type": "email", "required": False},
                {
                    "key": "visit_type",
                    "label": "Visit Type",
                    "type": "select",
                    "required": True,
                    "constraints": {"options": ["opd", "diag"]},
                },
                {
                    "key": "consent_dpdp",
                    "label": "DPDP Consent",
                    "type": "boolean",
                    "required": True,
                },
            ],
        ),
        (
            "acme-employee-onboarding",
            "Employee & Clinical Staff Onboarding",
            "hr",
            "internal",
            [
                {"key": "staff_name", "label": "Employee Name", "type": "text", "required": True},
                {"key": "dept", "label": "Department", "type": "text", "required": True},
                {"key": "join_date", "label": "Joining Date", "type": "date", "required": True},
                {"key": "work_email", "label": "Work Email", "type": "email", "required": True},
                {
                    "key": "id_doc_ref",
                    "label": "Verification File Ref",
                    "type": "file",
                    "required": False,
                },
            ],
        ),
        (
            "acme-equipment-request",
            "Medical Equipment Procurement Request",
            "procurement",
            "internal",
            [
                {
                    "key": "equipment_name",
                    "label": "Equipment Name",
                    "type": "text",
                    "required": True,
                },
                {"key": "quantity", "label": "Quantity", "type": "number", "required": True},
                {"key": "needed_by", "label": "Needed By", "type": "date", "required": True},
                {
                    "key": "priority",
                    "label": "Priority",
                    "type": "radio",
                    "required": True,
                    "constraints": {"options": ["routine", "urgent"]},
                },
            ],
        ),
        (
            "acme-procurement-rfp",
            "Hospital Supply Procurement Request",
            "procurement",
            "internal",
            [
                {"key": "item_summary", "label": "Item Summary", "type": "text", "required": True},
                {
                    "key": "estimated_inr",
                    "label": "Estimated INR",
                    "type": "number",
                    "required": True,
                },
            ],
        ),
        (
            "acme-insurance-claim-doc",
            "Insurance Pre-Authorization & TPA Checklist",
            "finance",
            "both",
            [
                {
                    "key": "policy_ref",
                    "label": "Policy Reference",
                    "type": "text",
                    "required": True,
                },
                {"key": "tpa_name", "label": "TPA Partner", "type": "text", "required": True},
                {
                    "key": "admission_date",
                    "label": "Admission Date",
                    "type": "date",
                    "required": True,
                },
            ],
        ),
        (
            "acme-hospital-feedback",
            "Patient & Attendant Hospital Feedback",
            "quality",
            "external",
            [
                {
                    "key": "facility",
                    "label": "Hospital Facility",
                    "type": "text",
                    "required": True,
                },
                {"key": "rating", "label": "Experience Rating", "type": "number", "required": True},
                {"key": "comments", "label": "Feedback", "type": "textarea", "required": False},
            ],
        ),
        (
            "acme-it-service-request",
            "Hospital IT & EMR Service Request",
            "it",
            "internal",
            [
                {"key": "system_name", "label": "System / EMR", "type": "text", "required": True},
                {"key": "summary", "label": "Request Summary", "type": "text", "required": True},
            ],
        ),
        (
            "acme-compliance-declaration",
            "Annual DPDP & NABH Compliance Declaration",
            "compliance",
            "both",
            [
                {
                    "key": "attestor_name",
                    "label": "Attestor Name",
                    "type": "text",
                    "required": True,
                },
                {
                    "key": "attested_on",
                    "label": "Attestation Date",
                    "type": "date",
                    "required": True,
                },
                {
                    "key": "confirmed",
                    "label": "Policy Confirmed",
                    "type": "boolean",
                    "required": True,
                },
            ],
        ),
        (
            "acme-data-access-intake",
            "Data Principal Access / Erasure Intake",
            "privacy",
            "external",
            [
                {
                    "key": "requester_name",
                    "label": "Requester Name",
                    "type": "text",
                    "required": True,
                },
                {"key": "email", "label": "Contact Email", "type": "email", "required": True},
                {
                    "key": "request_kind",
                    "label": "Request Kind",
                    "type": "select",
                    "required": True,
                    "constraints": {"options": ["access", "erasure"]},
                },
            ],
        ),
        (
            "acme-incident-report",
            "Clinical & Security Incident Reporting",
            "security",
            "internal",
            [
                {
                    "key": "incident_title",
                    "label": "Incident Title",
                    "type": "text",
                    "required": True,
                },
                {"key": "occurred_on", "label": "Occurred On", "type": "date", "required": True},
                {
                    "key": "severity",
                    "label": "Severity",
                    "type": "select",
                    "required": True,
                    "constraints": {"options": ["low", "medium", "high"]},
                },
            ],
        ),
    ]

    # Expand to 27 additional forms (28 total with existing acme-vendor-dpdp-kyc)
    for idx in range(11, 28):
        dept = DEPARTMENTS[idx % len(DEPARTMENTS)]
        form_specs.append(
            (
                f"acme-ops-checklist-{idx:02d}",
                f"{dept} Operational Checklist #{idx:02d}",
                dept.lower().replace(" ", "_"),
                "internal" if idx % 2 == 0 else "both",
                [
                    {
                        "key": "item_title",
                        "label": "Checklist Item",
                        "type": "text",
                        "required": True,
                    },
                    {"key": "checked_on", "label": "Checked On", "type": "date", "required": True},
                    {
                        "key": "passed",
                        "label": "Passed Verification",
                        "type": "boolean",
                        "required": True,
                    },
                ],
            )
        )

    form_ids: list[uuid.UUID] = list(existing_forms.values())
    form_key_to_id: dict[str, uuid.UUID] = dict(existing_forms)
    for key, title, category, audience, fields in form_specs:
        if key in form_key_to_id:
            continue
        f_view = forms_svc.create_form(
            ctx,
            admin_p,
            key=key,
            title=title,
            category=category,
            audience=audience,
            schema=_build_form_schema(title, fields),
        )
        fid = uuid.UUID(str(f_view["id"]))
        forms_svc.publish_form(ctx, admin_p, fid)
        form_ids.append(fid)
        form_key_to_id[key] = fid

    # Seed 520 total FormSubmissions (existing 1 + 519 new) via client_submission_id
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        existing_sub_keys = set(
            s.execute(
                select(FormSubmission.client_submission_id).where(
                    FormSubmission.client_submission_id.is_not(None)
                )
            ).scalars()
        )
        current_sub_count = s.execute(select(func.count(FormSubmission.id))).scalar_one()

    needed = max(0, 520 - current_sub_count)
    synthetic_names = (
        "Aarav Sharma",
        "Diya Nair",
        "Kabir Verma",
        "Meera Iyer",
        "Rohan Kulkarni",
        "Ananya Menon",
        "Vikram Rao",
        "Sneha Patel",
        "Karthik Reddy",
        "Pooja Joshi",
    )
    ordered_keys = list(form_key_to_id.keys())
    for i in range(1, needed + 1):
        client_id = f"acme-demo-sub-{i:04d}"
        if client_id in existing_sub_keys:
            continue
        fkey = ordered_keys[(i - 1) % len(ordered_keys)]
        fid = form_key_to_id[fkey]
        person = synthetic_names[i % len(synthetic_names)]
        vid = active_vendors[i % len(active_vendors)][0] if "vendor" in fkey else None
        answers = _answers_for_form(fkey, i, person)

        sub = form_subs.create_submission(
            ctx,
            admin_p,
            fid,
            answers=answers,
            vendor_id=vid,
            client_submission_id=client_id,
        )
        sid = uuid.UUID(str(sub["id"]))
        # Keep ~10% as drafts, submit the rest, and review ~60% of submitted
        if i % 10 != 0:
            form_subs.submit_submission(ctx, admin_p, sid, answers=answers)
            if i % 5 in (1, 2):
                form_subs.review_submission(
                    ctx, reviewer_p, sid, decision="accepted", reason="Verified in Acme demo review"
                )
            elif i % 15 == 3:
                form_subs.review_submission(
                    ctx,
                    reviewer_p,
                    sid,
                    decision="returned_for_changes",
                    reason="Clarify supporting reference",
                )
            elif i % 25 == 4:
                form_subs.review_submission(
                    ctx, reviewer_p, sid, decision="rejected", reason="Incomplete synthetic record"
                )

    return form_ids


def _answers_for_form(fkey: str, i: int, person: str) -> dict[str, Any]:
    d_str = (date(2026, 1, 1) + timedelta(days=i % 330)).isoformat()
    if fkey == "acme-vendor-dpdp-kyc":
        return {"soc2_status": f"ISO 27001 & DPDP Assessed #{i}"}
    if fkey == "acme-patient-registration":
        return {
            "patient_name": f"{person} (Synthetic #{i})",
            "dob": "1990-05-14",
            "phone": f"+91-98450-{10000 + (i % 89999):05d}",
            "email": f"patient.demo{i}@synthetic.example.com",
            "visit_type": "opd" if i % 2 == 0 else "diag",
            "consent_dpdp": True,
        }
    if fkey == "acme-employee-onboarding":
        return {
            "staff_name": f"{person} #{i}",
            "dept": DEPARTMENTS[i % len(DEPARTMENTS)],
            "join_date": d_str,
            "work_email": f"staff{i}@acme-demo.example.com",
        }
    if fkey == "acme-equipment-request":
        return {
            "equipment_name": f"Patient Monitor Model-{100 + (i % 20)}",
            "quantity": 1 + (i % 5),
            "needed_by": d_str,
            "priority": "urgent" if i % 4 == 0 else "routine",
        }
    if fkey == "acme-procurement-rfp":
        return {"item_summary": f"Diagnostic consumables batch #{i}", "estimated_inr": 50000 + i}
    if fkey == "acme-insurance-claim-doc":
        return {
            "policy_ref": f"ACME-TPA-{i:05d}",
            "tpa_name": "Swasthya TPA Services",
            "admission_date": d_str,
        }
    if fkey == "acme-hospital-feedback":
        return {
            "facility": "Bengaluru Central",
            "rating": 4 + (i % 2),
            "comments": "Prompt diagnostics service.",
        }
    if fkey == "acme-it-service-request":
        return {"system_name": "Prana EMR", "summary": f"Access provisioning #{i}"}
    if fkey == "acme-compliance-declaration":
        return {"attestor_name": person, "attested_on": d_str, "confirmed": True}
    if fkey == "acme-data-access-intake":
        return {
            "requester_name": person,
            "email": f"subject{i}@synthetic.example.com",
            "request_kind": "access" if i % 2 == 0 else "erasure",
        }
    if fkey == "acme-incident-report":
        return {
            "incident_title": f"Mock Drill Incident #{i}",
            "occurred_on": d_str,
            "severity": ("low", "medium", "high")[i % 3],
        }
    return {"item_title": f"Routine Check #{i}", "checked_on": d_str, "passed": True}


def _seed_vault_and_documents(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    admin_p: Principal,
) -> list[uuid.UUID]:
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        existing_vault = set(s.execute(select(VaultItem.name)).scalars())
        existing_docs = {
            row[1]: row[0]
            for row in s.execute(select(LibraryDocument.id, LibraryDocument.name)).all()
        }

    vault_categories = (
        ("api_key", "Vendor SFTP / HL7 API Key"),
        ("certificate", "Biomedical Calibration Certificate"),
        ("credential", "Hospital Portal Service Credential"),
        ("secret_note", "Signed Agreement & Compliance Attestation Key"),
        ("certificate", "NABH & ISO 27001 Audit Certificate"),
        ("secret_note", "Insurance TPA Encryption Token"),
        ("api_key", "Diagnostic Lab LIS Webhook Token"),
        ("credential", "Employee Onboarding Vault Record"),
        ("secret_note", "Procurement Escrow Verification Note"),
        ("secret_note", "Internal Healthcare Policy Archive Key"),
    )
    # 219 new VaultItems (+1 existing = 220 total), all using real AES-256-GCM envelope encryption
    for i in range(1, 220):
        kind, label = vault_categories[(i - 1) % len(vault_categories)]
        name = f"Acme {label} #{i:03d}"
        if name in existing_vault:
            continue
        vault_svc.create_item(
            ctx,
            admin_p,
            kind=kind,
            name=name,
            secret_value=f"AcmeDemo#Vault2026!{i:04d}XyZ",
            description=f"Synthetic healthcare vault entry ({label}) for Acme Healthcare India.",
            tags=["acme-demo", "healthcare", kind],
        )

    doc_categories = (
        "Signed_Vendor_Agreement",
        "Hospital_Service_Contract",
        "Equipment_Maintenance_Cert",
        "Employee_Onboarding_Doc",
        "Vendor_KYC_Sample",
        "Internal_Healthcare_Policy",
        "Compliance_Evidence",
        "Insurance_TPA_Record",
        "Procurement_PO_Record",
        "Laboratory_SOP_Doc",
    )
    doc_ids: list[uuid.UUID] = list(existing_docs.values())
    for i in range(1, 41):
        cat = doc_categories[(i - 1) % len(doc_categories)]
        fname = f"Acme_{cat}_{i:02d}.txt"
        if fname in existing_docs:
            continue
        payload = (
            f"ACME HEALTHCARE INDIA — SYNTHETIC DEMO DOCUMENT\n"
            f"Category: {cat}\n"
            f"Document Number: DOC-ACME-{i:04d}\n"
            f"All names, clinics, and identifiers are strictly synthetic.\n"
        ).encode()
        d_view = doc_library.upload(
            ctx,
            admin_p,
            name=fname,
            data=payload,
            version_note=f"Initial demo seed v1 ({cat})",
        )
        doc_ids.append(uuid.UUID(str(d_view["id"])))

    return doc_ids


def _ensure_prompt_templates(ctx: PlatformContext, task_keys: tuple[str, ...]) -> None:
    with unscoped_session(ctx.engine) as s:
        existing = set(
            s.execute(
                select(PromptTemplate.task_key).where(PromptTemplate.status == "active")
            ).scalars()
        )
        for tkey in task_keys:
            if tkey in existing:
                continue
            tpl = create_draft_template(
                s,
                task_key=tkey,
                system_prompt=f"Seeded baseline prompt for {tkey}.",
                user_template="Analyze subject: {{subject_summary}}",
            )
            publish_template(s, tpl.id)


def _seed_ai_jobs(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    admin_p: Principal,
    contract_ids: list[uuid.UUID],
    vendor_ids: list[uuid.UUID],
    form_ids: list[uuid.UUID],
) -> None:
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        existing_keys = set(
            s.execute(select(AiJob.idempotency_key).where(AiJob.idempotency_key.is_not(None)))
            .scalars()
            .all()
        )
        submission_ids = list(
            s.execute(
                select(FormSubmission.id).where(FormSubmission.status == "submitted").limit(50)
            ).scalars()
        )

    ai_task_specs: tuple[tuple[str, str], ...] = (
        ("contract_summary", "contracts"),
        ("contract_clause_identification", "contracts"),
        ("contract_metadata_extraction", "contracts"),
        ("contract_risk_summary", "contracts"),
        ("contract_obligation_extraction", "contracts"),
        ("vendor_document_extraction", "vendors"),
        ("vendor_risk_summary", "vendors"),
        ("form_response_analysis", "forms"),
        ("form_submission_summary", "forms"),
    )
    _ensure_prompt_templates(ctx, tuple({t for t, _ in ai_task_specs}))

    gateway = build_ai_gateway(ctx.engine)
    for i in range(1, 110):
        idem_key = f"demo-acme-ai-job-{i:04d}"
        if idem_key in existing_keys:
            continue
        task_key, mod = ai_task_specs[(i - 1) % len(ai_task_specs)]
        if mod == "contracts":
            subj_id = contract_ids[(i - 1) % len(contract_ids)]
        elif mod == "vendors":
            subj_id = vendor_ids[(i - 1) % len(vendor_ids)]
        else:
            subj_id = submission_ids[(i - 1) % len(submission_ids)]

        job = gateway.submit_job(
            ctx,
            admin_p,
            task_key=task_key,
            subject_module=mod,
            subject_id=subj_id,
            source_document_ids=[],
            idempotency_key=idem_key,
            data_classification="internal",
        )
        # Execute first 30 jobs using DeterministicRuleProvider (honest baseline, no fake LLM)
        if i <= 30:
            gateway.execute_job(ctx, tenant_id, uuid.UUID(str(job["id"])))


def _seed_privacy_and_compliance(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    compliance_p: Principal,
    contract_ids: list[uuid.UUID],
    vendor_ids: list[uuid.UUID],
) -> None:
    with tenant_session(tenant_id, ctx.engine, compliance_p.user_id) as s:
        existing_dsars = set(s.execute(select(PrivacyRequest.request_number)).scalars())
        existing_ctrls = set(s.execute(select(ComplianceControl.control_code)).scalars())
        existing_holds = set(s.execute(select(LegalHold.hold_code)).scalars())
        existing_ret = set(s.execute(select(RetentionRule.rule_key)).scalars())
        existing_inv = set(s.execute(select(ProcessingRecord.record_key)).scalars())
        existing_ev = set(s.execute(select(EvidenceItem.title)).scalars())
        existing_assess = set(
            s.execute(
                select(DeletionAssessment.idempotency_key).where(
                    DeletionAssessment.idempotency_key.is_not(None)
                )
            ).scalars()
        )

    # 1. Processing Records (11 new + 1 existing = 12)
    inv_specs = (
        ("PROC-ACME-PATIENT-REG", "Synthetic Patient Registration", "consent", "Clinical Admin"),
        ("PROC-ACME-DIAG-LAB", "Diagnostic Lab Referral Processing", "contract", "Diagnostics"),
        ("PROC-ACME-EMP-HR", "Employee & Clinical Staff HR Records", "contract", "Human Resources"),
        ("PROC-ACME-BIOMED-AMC", "Medical Equipment Maintenance Logs", "contract", "Operations"),
        ("PROC-ACME-TPA-CLAIMS", "Insurance TPA Pre-Authorization", "contract", "Finance"),
        ("PROC-ACME-AUDIT-LOG", "Security & Compliance Audit Logging", "legal_obligation", "IT"),
        (
            "PROC-ACME-INCIDENT",
            "Clinical & Security Incident Tracking",
            "legal_obligation",
            "Legal",
        ),
        (
            "PROC-ACME-VENDOR-KYC",
            "Vendor DPDP & Security Onboarding",
            "legitimate_interests",
            "Procurement",
        ),
        ("PROC-ACME-TELEMED", "Telemedicine Session Governance", "consent", "Clinical Admin"),
        ("PROC-ACME-COLDCHAIN", "Pharma Cold-Chain Telemetry", "contract", "Procurement"),
        (
            "PROC-ACME-POLICY-GOV",
            "Internal Healthcare Policy Governance",
            "legitimate_interests",
            "Compliance",
        ),
    )
    for rkey, name, basis, dept in inv_specs:
        if rkey not in existing_inv:
            privacy_inventory.create_processing_record(
                ctx,
                compliance_p,
                record_key=rkey,
                name=name,
                purpose=f"Synthetic demo governance record for {name}.",
                lawful_basis=basis,
                data_categories=["contact_info", "operational_records"],
                data_subjects=["synthetic_stakeholders"],
                data_classification="internal",
                owner_department=dept,
            )

    # 2. DSARs (13 new + 1 existing = 14)
    dsar_kinds = ("access", "erasure", "rectification", "portability", "restriction")
    for i in range(2, 15):
        req_no = f"DSAR-ACME-{i:03d}"
        if req_no not in existing_dsars:
            dsar = privacy_dsar.create_privacy_request(
                ctx,
                compliance_p,
                request_number=req_no,
                kind=dsar_kinds[i % len(dsar_kinds)],
                subject_ref=f"subject:acme-demo-{i:03d}",
                subject_email=f"subject{i:03d}@acme-demo.example.com",
                requester_name=f"Synthetic Principal {i:03d}",
                due_at=datetime(2027, 2, 1 + (i % 20), tzinfo=UTC),
            )
            did = uuid.UUID(str(dsar["id"]))
            if i % 3 == 0:
                privacy_dsar.verify_request_identity(
                    ctx, compliance_p, request_id=did, verification_method="government_id"
                )
                privacy_dsar.start_privacy_request(ctx, compliance_p, request_id=did)
            elif i % 4 == 1:
                privacy_dsar.verify_request_identity(
                    ctx, compliance_p, request_id=did, verification_method="government_id"
                )

    # 3. Retention Rules (9 new + 1 existing = 10)
    ret_specs = (
        (
            "RET-ACME-CONTRACT-7Y",
            "contracts",
            "executed_agreements",
            "contract_terminated",
            2555,
            "archive",
        ),
        (
            "RET-ACME-CONTRACT-EXP",
            "contracts",
            "expired_agreements",
            "contract_expired",
            1825,
            "archive",
        ),
        (
            "RET-ACME-FORMS-3Y",
            "forms",
            "patient_intake_demo",
            "submission_submitted",
            1095,
            "anonymize",
        ),
        (
            "RET-ACME-FORMS-DEC",
            "forms",
            "vendor_questionnaire",
            "submission_decided",
            1825,
            "archive",
        ),
        (
            "RET-ACME-DOCS-5Y",
            "documents",
            "clinical_policy_docs",
            "extraction_deactivated",
            1825,
            "archive",
        ),
        (
            "RET-ACME-VENDORS-DEC",
            "vendors",
            "vendor_risk_reviews",
            "vendor_decided",
            2555,
            "archive",
        ),
        (
            "RET-ACME-ALL-7Y",
            "all",
            "statutory_audit_records",
            "owner_adapter_lifecycle",
            2555,
            "archive",
        ),
        (
            "RET-ACME-EMP-8Y",
            "contracts",
            "employment_agreements",
            "contract_terminated",
            2920,
            "archive",
        ),
        (
            "RET-ACME-INCIDENT-5Y",
            "forms",
            "incident_reports",
            "submission_submitted",
            1825,
            "archive",
        ),
    )
    ret_ids: list[uuid.UUID] = []
    for rkey, scope, dclass, anchor, days, action in ret_specs:
        if rkey not in existing_ret:
            rr = privacy_retention.create_retention_rule(
                ctx,
                compliance_p,
                rule_key=rkey,
                module_scope=scope,
                data_class=dclass,
                anchor_event=anchor,
                retention_days=days,
                action=action,
            )
            ret_ids.append(uuid.UUID(str(rr["id"])))

    # 4. Legal Holds (7 new + 1 existing = 8)
    for i in range(2, 9):
        hcode = f"HOLD-ACME-{i:02d}"
        if hcode not in existing_holds:
            subj = (
                contract_ids[i % len(contract_ids)]
                if i % 2 == 0
                else vendor_ids[i % len(vendor_ids)]
            )
            mod = "contracts" if i % 2 == 0 else "vendors"
            hold = privacy_holds.place_legal_hold(
                ctx,
                compliance_p,
                hold_code=hcode,
                scope_module=mod,
                scope_subject_id=subj,
                reason_code="regulatory_inquiry",
                reason=f"Synthetic healthcare compliance hold #{i:02d}.",
            )
            if i == 8:
                privacy_holds.release_legal_hold(
                    ctx,
                    compliance_p,
                    hold_id=uuid.UUID(str(hold["id"])),
                    release_reason="Demo audit verification completed.",
                )

    # 5. Compliance Controls (13 new + 1 existing = 14) & Evidence (16)
    ctrl_ids: list[uuid.UUID] = []
    ctrl_specs = (
        ("DPDP-CTRL-02", "DPDP", "Consent Capture & Withdrawal", "implemented"),
        ("DPDP-CTRL-03", "DPDP", "Data Principal Rights SLA", "in_progress"),
        ("NABH-CTRL-01", "NABH", "Biomedical Equipment Calibration Logs", "implemented"),
        ("NABH-CTRL-02", "NABH", "Clinical Staff Credential Verification", "implemented"),
        ("NABH-CTRL-03", "NABH", "Emergency Bio-Waste Disposal SLA", "needs_review"),
        ("ISO-CTRL-01", "ISO27001", "Vault Envelope Encryption Controls", "implemented"),
        ("ISO-CTRL-02", "ISO27001", "Vendor Security Assessment Gate", "implemented"),
        ("ISO-CTRL-03", "ISO27001", "24-Hour Incident Escalation", "in_progress"),
        ("ISO-CTRL-04", "ISO27001", "Access Review & Role Segregation", "implemented"),
        ("DPDP-CTRL-04", "DPDP", "Processor DPA Clause Enforcement", "implemented"),
        ("DPDP-CTRL-05", "DPDP", "Retention & Legal Hold Governance", "in_progress"),
        ("NABH-CTRL-04", "NABH", "Cold-Chain Temperature Compliance", "not_started"),
        ("ISO-CTRL-05", "ISO27001", "Backup & Disaster Recovery Drill", "implemented"),
    )
    for ccode, fw, title, target_st in ctrl_specs:
        if ccode not in existing_ctrls:
            ctrl = privacy_controls.create_control(
                ctx,
                compliance_p,
                control_code=ccode,
                framework=fw,
                title=title,
                description=f"Acme Healthcare India {fw} control: {title}.",
                owner_user_id=compliance_p.user_id,
            )
            cid = uuid.UUID(str(ctrl["id"]))
            if target_st != "not_started":
                privacy_controls.update_control(ctx, compliance_p, control_id=cid, status=target_st)

    with tenant_session(tenant_id, ctx.engine, compliance_p.user_id) as s:
        ctrl_ids = list(s.execute(select(ComplianceControl.id)).scalars())

    for i in range(1, 17):
        etitle = f"Acme Compliance Evidence Artifact #{i:02d}"
        if etitle in existing_ev or not ctrl_ids:
            continue
        ev_type = "system_attestation" if i % 2 == 0 else "external_reference"
        ev = privacy_evidence.register_evidence(
            ctx,
            compliance_p,
            title=etitle,
            evidence_type=ev_type,
            control_id=ctrl_ids[(i - 1) % len(ctrl_ids)],
            external_ref=(
                None
                if ev_type == "system_attestation"
                else f"https://compliance.acme-demo.example.com/evidence/{i:04d}"
            ),
        )
        if i % 2 == 0:
            privacy_evidence.verify_evidence(
                ctx,
                compliance_p,
                evidence_id=uuid.UUID(str(ev["id"])),
                verification_notes="Verified during Acme demo compliance review.",
            )

    # 6. Deletion Assessments (8 dry-run assessments)
    for i in range(1, 9):
        akey = f"acme-demo-assess-{i:03d}"
        if akey in existing_assess:
            continue
        scope = "contracts" if i % 2 == 0 else "vendors"
        subj = (
            contract_ids[i % len(contract_ids)] if i % 2 == 0 else vendor_ids[i % len(vendor_ids)]
        )
        privacy_assessments.create_deletion_assessment(
            ctx,
            compliance_p,
            scope_module=scope,
            subject_ref=f"{scope}:{subj}",
            subject_id=subj,
            idempotency_key=akey,
        )


def _seed_workflows(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    admin_p: Principal,
    approver_p: Principal,
    contract_ids: list[uuid.UUID],
    form_ids: list[uuid.UUID],
) -> None:
    with tenant_session(tenant_id, ctx.engine, admin_p.user_id) as s:
        existing_wf = set(s.execute(select(Workflow.name)).scalars())
        existing_tasks = set(s.execute(select(WorkflowTask.title)).scalars())

    for i in range(1, 16):
        wname = f"Acme Healthcare Approval Workflow #{i:02d}"
        if wname in existing_wf:
            continue
        wf = workflow_svc.create_workflow(
            ctx,
            admin_p,
            name=wname,
            description=f"Cross-module governance workflow #{i:02d} for Acme Healthcare India.",
            contract_id=contract_ids[i % len(contract_ids)] if i % 2 == 0 else None,
            form_id=form_ids[i % len(form_ids)] if i % 2 == 1 else None,
        )
        wid = uuid.UUID(str(wf["id"]))
        for t_idx in range(1, 3):
            tname = f"Step {t_idx}: Review & Sign-Off (WF #{i:02d})"
            task = workflow_svc.create_workflow_task(
                ctx,
                admin_p,
                workflow_id=wid,
                name=tname,
                description="Verify compliance, legal terms, and clinical SLA.",
                required_for_state="approved",
                assignee_id=approver_p.user_id,
            )
            if i <= 6 and t_idx == 1:
                workflow_svc.complete_workflow_task(
                    ctx, approver_p, wid, uuid.UUID(str(task["id"]))
                )

    for i in range(1, 16):
        ttitle = f"Acme Governance Action Item #{i:02d}"
        if ttitle in existing_tasks:
            continue
        t = workflow_svc.create_task(
            ctx,
            admin_p,
            title=ttitle,
            description="Follow up on contract renewal, vendor KYC, or NABH evidence.",
            assignee_id=approver_p.user_id,
            due_at=datetime(2027, 1, 5 + i, tzinfo=UTC),
        )
        if i <= 5:
            workflow_svc.complete_task(ctx, approver_p, uuid.UUID(str(t["id"])))


def expand_acme_healthcare_india(
    ctx: PlatformContext,
    *,
    tenant_id: uuid.UUID,
    admin_p: Principal,
    compliance_p: Principal,
    password: str,
    ensure_secondary_user: Any,
) -> dict[str, Any]:
    """Idempotently expand Acme Healthcare India across all 5+ modules."""
    team_principals = _seed_team_users(ctx, tenant_id, password, ensure_secondary_user)
    approver_p = next(
        (p for p in team_principals if "contract.approve" in p.permissions),
        admin_p,
    )

    reviewer_p = next(
        (
            p
            for p in team_principals
            if "form.review" in p.permissions and p.user_id != admin_p.user_id
        ),
        admin_p,
    )

    vendors = _seed_vendors(ctx, tenant_id, admin_p)
    active_vendors = [(vid, name) for vid, name, st in vendors if st == "active"]
    all_vendor_ids = [vid for vid, _, _ in vendors]

    template_map, clause_ids = _seed_templates_and_clauses(ctx, tenant_id, admin_p)
    contract_ids = _seed_contracts(
        ctx, tenant_id, admin_p, approver_p, active_vendors, template_map, clause_ids
    )
    form_ids = _seed_forms_and_submissions(ctx, tenant_id, admin_p, reviewer_p, active_vendors)
    _seed_vault_and_documents(ctx, tenant_id, admin_p)
    _seed_ai_jobs(ctx, tenant_id, admin_p, contract_ids, all_vendor_ids, form_ids)
    _seed_privacy_and_compliance(ctx, tenant_id, compliance_p, contract_ids, all_vendor_ids)
    _seed_workflows(ctx, tenant_id, admin_p, approver_p, contract_ids, form_ids)

    return {
        "team_users_added": len(team_principals),
        "vendors": len(vendors),
        "contracts": len(contract_ids),
        "forms": len(form_ids),
    }
