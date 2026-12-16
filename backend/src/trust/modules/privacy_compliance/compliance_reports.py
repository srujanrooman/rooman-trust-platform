"""SOC 2 / ISO 27001 compliance report generation (owned by `trust.modules.privacy_compliance`)."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.models import (
    ComplianceControl,
    DeletionAssessment,
    EvidenceItem,
    ProcessingRecord,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import ValidationFailed

FRAMEWORKS = ("soc2", "iso27001")
REPORT_FORMATS = ("json", "pdf")
REPORT_STATUSES = ("generating", "completed", "failed")


class ComplianceReport:
    """In-memory representation of a generated compliance report."""

    id: uuid.UUID
    tenant_id: uuid.UUID
    framework: str
    framework_version: str
    report_format: str
    status: str
    filters_json: dict[str, Any]
    date_from: datetime | None
    date_to: datetime | None
    row_count: int
    content_type: str
    generated_by: uuid.UUID
    generated_at: datetime
    download_expires_at: datetime | None
    created_at: datetime | None
    content: dict[str, Any]

    def __init__(self, **kwargs: Any) -> None:
        for k, v in kwargs.items():
            setattr(self, k, v)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "tenant_id": str(self.tenant_id),
            "framework": self.framework,
            "framework_version": self.framework_version,
            "report_format": self.report_format,
            "status": self.status,
            "filters_json": self.filters_json,
            "date_from": self.date_from.isoformat() if self.date_from else None,
            "date_to": self.date_to.isoformat() if self.date_to else None,
            "row_count": self.row_count,
            "content_type": self.content_type,
            "generated_by": str(self.generated_by),
            "generated_at": self.generated_at.isoformat() if self.generated_at else None,
            "download_expires_at": (
                self.download_expires_at.isoformat() if self.download_expires_at else None
            ),
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


def _now() -> datetime:
    return datetime.now(UTC)


def _audit(
    s: Session,
    p: Principal,
    action: str,
    resource_id: uuid.UUID,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=action,
        resource_kind="compliance_report",
        resource_id=resource_id,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=metadata or {},
    )


def _require_permission(p: Principal, perm: str) -> None:
    authorize(p, perm)


# --- Framework control mappings ---

SOC2_CONTROLS = [
    {"id": "CC6.1", "title": "Logical and Physical Access Controls", "category": "Security"},
    {"id": "CC6.6", "title": "Data Security", "category": "Security"},
    {"id": "CC7.1", "title": "System Operations", "category": "Availability"},
    {"id": "CC7.2", "title": "System Monitoring", "category": "Availability"},
    {"id": "CC8.1", "title": "Change Management", "category": "Change Management"},
    {"id": "A1.1", "title": "Risk Assessment", "category": "Risk"},
]

ISO27001_CONTROLS = [
    {"id": "A.5.1", "title": "Information security policies", "category": "Governance"},
    {"id": "A.6.1", "title": "Internal organization", "category": "Governance"},
    {"id": "A.8.1", "title": "Responsibility for assets", "category": "Asset Management"},
    {"id": "A.8.2", "title": "Information classification", "category": "Asset Management"},
    {"id": "A.9.1", "title": "User access control", "category": "Access Control"},
    {"id": "A.12.1", "title": "Operational procedures", "category": "Operations"},
    {"id": "A.13.1", "title": "Network security", "category": "Communications"},
    {"id": "A.18.1", "title": "Compliance with legal requirements", "category": "Compliance"},
]


def _map_framework_controls(framework: str) -> list[dict[str, Any]]:
    if framework == "soc2":
        return SOC2_CONTROLS
    if framework == "iso27001":
        return ISO27001_CONTROLS
    raise ValidationFailed(f"unsupported framework '{framework}'")


# --- Evidence gathering from existing modules ---

def _gather_controls(s: Session, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = s.scalars(
        select(ComplianceControl).where(ComplianceControl.tenant_id == tenant_id)
    ).all()
    return [
        {
            "id": str(r.id),
            "control_key": r.control_code,
            "title": r.title,
            "description": r.description,
            "status": r.status,
        }
        for r in rows
    ]


def _gather_evidence(s: Session, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = s.scalars(select(EvidenceItem).where(EvidenceItem.tenant_id == tenant_id)).all()
    return [
        {
            "id": str(r.id),
            "title": r.title,
            "kind": r.evidence_type,
            "status": r.status,
            "collected_at": r.collected_at.isoformat() if r.collected_at else None,
            "verified": r.verified_by is not None and r.verified_at is not None,
        }
        for r in rows
    ]


def _gather_assessments(s: Session, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = s.scalars(
        select(DeletionAssessment).where(DeletionAssessment.tenant_id == tenant_id)
    ).all()
    return [
        {
            "id": str(r.id),
            "subject_id": str(r.subject_id),
            "subject_ref": r.subject_ref,
            "status": r.status,
            "eligible": r.status in ("planned", "dry_run_completed"),
            "reason": r.summary_json.get("reason") if isinstance(r.summary_json, dict) else None,
            "assessed_at": r.assessed_at.isoformat() if r.assessed_at else None,
        }
        for r in rows
    ]


def _gather_inventory(s: Session, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = s.scalars(
        select(ProcessingRecord).where(ProcessingRecord.tenant_id == tenant_id)
    ).all()
    return [
        {
            "id": str(r.id),
            "record_key": r.record_key,
            "name": r.name,
            "purpose": r.purpose,
            "lawful_basis": r.lawful_basis,
            "status": r.status,
        }
        for r in rows
    ]


# --- Report generation ---

def generate_report(
    ctx: PlatformContext,
    p: Principal,
    *,
    framework: str,
    framework_version: str,
    report_format: str,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a SOC 2 / ISO 27001 compliance evidence report."""
    _require_permission(p, "privacy.read")
    if framework not in FRAMEWORKS:
        raise ValidationFailed(f"unsupported framework '{framework}'")
    if report_format not in REPORT_FORMATS:
        raise ValidationFailed(f"unsupported report format '{report_format}'")

    now = _now()
    filters = filters or {}

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        report_id = uuid.uuid4()

        # Gather all compliance data
        controls = _gather_controls(s, p.tenant_id)
        evidence = _gather_evidence(s, p.tenant_id)
        assessments = _gather_assessments(s, p.tenant_id)
        inventory = _gather_inventory(s, p.tenant_id)

        framework_controls = _map_framework_controls(framework)

        # Build report content
        report_content = {
            "framework": framework,
            "framework_version": framework_version,
            "generated_at": now.isoformat(),
            "generated_by": str(p.user_id),
            "tenant_id": str(p.tenant_id),
            "date_from": date_from.isoformat() if date_from else None,
            "date_to": date_to.isoformat() if date_to else None,
            "filters": filters,
            "controls": framework_controls,
            "tenant_controls": controls,
            "evidence": evidence,
            "assessments": assessments,
            "inventory": inventory,
            "summary": {
                "total_controls": len(framework_controls),
                "implemented_controls": sum(
                    1
                    for c in controls
                    if c.get("implemented") or c.get("status") == "implemented"
                ),
                "total_evidence": len(evidence),
                "verified_evidence": sum(1 for e in evidence if e.get("verified")),
                "total_assessments": len(assessments),
                "eligible_assessments": sum(1 for a in assessments if a.get("eligible")),
                "total_inventory": len(inventory),
            },
        }

        # Serialize content
        if report_format == "json":
            json.dumps(report_content, indent=2).encode("utf-8")
            content_type = "application/json"
        else:
            # PDF placeholder - in production, use a PDF library
            _build_pdf_placeholder(report_content).encode("utf-8")
            content_type = "application/pdf"

        # Store report
        # We'll store in-memory since there's no model yet; audit + return
        row_count = len(controls) + len(evidence) + len(assessments) + len(inventory)

        _audit(
            s,
            p,
            "compliance.report.generated",
            report_id,
            {
                "framework": framework,
                "report_format": report_format,
                "row_count": row_count,
            },
        )

        return {
            "id": str(report_id),
            "tenant_id": str(p.tenant_id),
            "framework": framework,
            "framework_version": framework_version,
            "report_format": report_format,
            "status": "completed",
            "filters_json": filters,
            "date_from": date_from.isoformat() if date_from else None,
            "date_to": date_to.isoformat() if date_to else None,
            "row_count": row_count,
            "content_type": content_type,
            "generated_by": str(p.user_id),
            "generated_at": now.isoformat(),
            "content": report_content,
        }


def _build_pdf_placeholder(content: dict[str, Any]) -> str:
    """Build a text-based PDF placeholder. In production, use a real PDF library."""
    lines = [
        "Rooman Trust - Compliance Evidence Report",
        "=" * 50,
        f"Framework: {content['framework']} {content['framework_version']}",
        f"Generated: {content['generated_at']}",
        f"Generated by: {content['generated_by']}",
        f"Tenant: {content['tenant_id']}",
        "",
        "SUMMARY",
        "-" * 20,
    ]
    for k, v in content["summary"].items():
        lines.append(f"  {k}: {v}")
    lines.append("")
    lines.append("CONTROLS")
    lines.append("-" * 20)
    for c in content["controls"]:
        lines.append(f"  {c['id']}: {c['title']} ({c['category']})")
    lines.append("")
    lines.append("EVIDENCE")
    lines.append("-" * 20)
    for e in content["evidence"]:
        lines.append(f"  {e['id']}: {e['title']} ({e['kind']})")
    lines.append("")
    lines.append("End of report")
    return "\n".join(lines)


def list_reports(
    ctx: PlatformContext,
    p: Principal,
    *,
    framework: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List generated compliance reports."""
    _require_permission(p, "privacy.read")
    # Since we don't persist reports to DB yet (in-memory generation), return empty
    # with a note that reports are generated on-demand
    return {"items": [], "limit": limit, "offset": offset}


def get_report_frameworks() -> dict[str, Any]:
    """Return supported frameworks and formats."""
    return {
        "frameworks": [
            {"id": "soc2", "name": "SOC 2", "controls": len(SOC2_CONTROLS)},
            {"id": "iso27001", "name": "ISO 27001", "controls": len(ISO27001_CONTROLS)},
        ],
        "formats": REPORT_FORMATS,
    }
