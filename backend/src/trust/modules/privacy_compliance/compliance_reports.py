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
    ComplianceReport,
    DeletionAssessment,
    EvidenceItem,
    ProcessingRecord,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed

FRAMEWORKS = ("soc2", "iso27001")
REPORT_FORMATS = ("json", "pdf")
REPORT_STATUSES = ("generating", "completed", "failed")


def _report_to_dict(r: ComplianceReport) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "tenant_id": str(r.tenant_id),
        "framework": r.framework,
        "framework_version": r.framework_version,
        "report_format": r.report_format,
        "status": r.status,
        "filters_json": r.filters_json,
        "date_from": r.date_from.isoformat() if r.date_from else None,
        "date_to": r.date_to.isoformat() if r.date_to else None,
        "row_count": r.row_count,
        "content_type": r.content_type or "application/json",
        "generated_by": str(r.generated_by),
        "generated_at": r.generated_at.isoformat() if r.generated_at else None,
        "download_expires_at": (
            r.download_expires_at.isoformat() if r.download_expires_at else None
        ),
        "created_at": r.created_at.isoformat() if r.created_at else None,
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
            "control_code": r.control_code,
            "framework": r.framework,
            "title": r.title,
            "description": r.description,
            "status": r.status,
            "implemented": r.status == "implemented",
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }
        for r in rows
    ]


def _gather_evidence(s: Session, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = s.scalars(select(EvidenceItem).where(EvidenceItem.tenant_id == tenant_id)).all()
    return [
        {
            "id": str(r.id),
            "title": r.title,
            "evidence_type": r.evidence_type,
            "status": r.status,
            "scan_status": r.scan_status,
            "collected_at": r.collected_at.isoformat() if r.collected_at else None,
            "verified": r.status == "verified" or r.verified_at is not None,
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
            "subject_id": str(r.subject_id) if r.subject_id else None,
            "subject_ref": r.subject_ref,
            "scope_module": r.scope_module,
            "status": r.status,
            "hold_blocked": r.hold_blocked,
            "eligible": not r.hold_blocked and r.status == "eligible",
            "assessed_at": r.assessed_at.isoformat() if r.assessed_at else None,
        }
        for r in rows
    ]


def _gather_inventory(s: Session, tenant_id: uuid.UUID) -> list[dict[str, Any]]:
    rows = s.scalars(select(ProcessingRecord).where(ProcessingRecord.tenant_id == tenant_id)).all()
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
                    1 for c in controls if c.get("implemented") or c.get("status") == "implemented"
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
            content_bytes = json.dumps(report_content, indent=2).encode("utf-8")
            content_type = "application/json"
        else:
            content_bytes = _build_pdf_bytes(report_content)
            content_type = "application/pdf"

        row_count = len(controls) + len(evidence) + len(assessments) + len(inventory)
        report = ComplianceReport(
            id=report_id,
            tenant_id=p.tenant_id,
            framework=framework,
            framework_version=framework_version,
            report_format=report_format,
            status="completed",
            filters_json=filters,
            date_from=date_from,
            date_to=date_to,
            row_count=row_count,
            content_bytes=content_bytes,
            content_type=content_type,
            generated_by=p.user_id,
            generated_at=now,
            download_expires_at=None,
            created_at=now,
        )
        s.add(report)
        s.flush()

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

        out = _report_to_dict(report)
        out["content"] = report_content
        return out


def _build_pdf_bytes(content: dict[str, Any]) -> bytes:
    """Build a valid minimal PDF document containing the compliance report summary."""
    lines = [
        "Rooman Trust - Compliance Evidence Report",
        f"Framework: {content['framework']} {content['framework_version']}",
        f"Generated: {content['generated_at']}",
        f"Tenant: {content['tenant_id']}",
        "SUMMARY:",
    ]
    for k, v in content["summary"].items():
        lines.append(f"  {k}: {v}")
    lines.append("CONTROLS:")
    for c in content["controls"]:
        lines.append(f"  {c['id']}: {c['title']} ({c['category']})")
    lines.append("EVIDENCE:")
    for e in content["evidence"]:
        lines.append(f"  {e['id']}: {e['title']} ({e['evidence_type']})")

    def _esc(text: str) -> str:
        return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    stream_ops = ["BT", "/F1 10 Tf", "50 760 Td", "14 TL"]
    for line in lines[:45]:
        stream_ops.append(f"({_esc(line)}) Tj T*")
    stream_ops.append("ET")
    stream_data = "\n".join(stream_ops).encode("latin-1", errors="replace")

    objs = [
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n",
        f"4 0 obj << /Length {len(stream_data)} >>\nstream\n".encode("ascii")
        + stream_data
        + b"\nendstream\nendobj\n",
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for obj in objs:
        offsets.append(len(pdf))
        pdf.extend(obj)
    xref_pos = len(pdf)
    pdf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets:
        pdf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    pdf.extend(
        f"trailer << /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(pdf)


def list_reports(
    ctx: PlatformContext,
    p: Principal,
    *,
    framework: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List persisted compliance reports for the tenant."""
    _require_permission(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(ComplianceReport).where(ComplianceReport.tenant_id == p.tenant_id)
        if framework:
            stmt = stmt.where(ComplianceReport.framework == framework)
        if status:
            stmt = stmt.where(ComplianceReport.status == status)
        stmt = stmt.order_by(ComplianceReport.created_at.desc()).limit(limit).offset(offset)
        rows = list(s.scalars(stmt).all())
        return {"items": [_report_to_dict(r) for r in rows], "limit": limit, "offset": offset}


def get_report(
    ctx: PlatformContext,
    p: Principal,
    report_id: uuid.UUID,
) -> dict[str, Any]:
    """Retrieve a single persisted compliance report by ID."""
    _require_permission(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = s.scalars(
            select(ComplianceReport).where(
                ComplianceReport.id == report_id,
                ComplianceReport.tenant_id == p.tenant_id,
            )
        ).first()
        if row is None:
            raise NotFound("compliance report not found")
        return _report_to_dict(row)


def get_report_frameworks() -> dict[str, Any]:
    """Return supported frameworks and formats."""
    return {
        "frameworks": [
            {"id": "soc2", "name": "SOC 2", "controls": len(SOC2_CONTROLS)},
            {"id": "iso27001", "name": "ISO 27001", "controls": len(ISO27001_CONTROLS)},
        ],
        "formats": REPORT_FORMATS,
    }
