"""CSV, PDF, JSON, and CEF audit report exports with bounded extraction and audit trails."""

from __future__ import annotations

import csv
import io
import json
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.security_audit.models import SecurityAuditExport, SecurityEvent
from trust.platform.security_audit.redaction import redact_dict
from trust.platform.security_audit.service import _build_event_query
from trust.platform.security_audit.siem import format_cef_event
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed

MAX_EXPORT_ROWS = 5000
ALLOWED_FORMATS = frozenset({"csv", "pdf", "json", "cef"})


def _now() -> datetime:
    return datetime.now(UTC)


def _escape_pdf_text(val: str) -> str:
    return val.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _build_pdf_report(rows: Sequence[SecurityEvent], *, tenant_id: uuid.UUID) -> bytes:
    lines = [
        "Rooman Trust Enterprise Security Audit Report",
        f"Tenant: {tenant_id} | Generated: {_now().isoformat()} | Events: {len(rows)}",
        "-" * 88,
    ]
    for ev in rows[:80]:
        lines.append(
            f"{ev.occurred_at.strftime('%Y-%m-%d %H:%M:%S')} | {ev.severity.upper():8s} | "
            f"{ev.category:12s} | {ev.action[:28]:28s} | {ev.outcome}"
        )

    content_ops = ["BT", "/F1 9 Tf", "40 760 Td", "12 TL"]
    for idx, line in enumerate(lines):
        safe = _escape_pdf_text(line[:110])
        if idx == 0:
            content_ops.append(f"({safe}) Tj")
        else:
            content_ops.append(f"T* ({safe}) Tj")
    content_ops.append("ET")
    stream_data = "\n".join(content_ops).encode("latin-1", errors="replace")

    objs = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n",
        f"4 0 obj\n<< /Length {len(stream_data)} >>\nstream\n".encode("ascii")
        + stream_data
        + b"\nendstream\nendobj\n",
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>\nendobj\n",
    ]
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.extend(
        f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(buf)


def _render_export_bytes(fmt: str, rows: Sequence[SecurityEvent], tenant_id: uuid.UUID) -> bytes:
    if fmt == "csv":
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(
            [
                "id",
                "occurred_at",
                "severity",
                "category",
                "action",
                "actor_id",
                "resource_kind",
                "resource_id",
                "outcome",
                "correlation_id",
                "metadata",
            ]
        )
        for ev in rows:
            writer.writerow(
                [
                    str(ev.id),
                    ev.occurred_at.isoformat(),
                    ev.severity,
                    ev.category,
                    ev.action,
                    str(ev.actor_id) if ev.actor_id else "",
                    ev.resource_kind,
                    ev.resource_id or "",
                    ev.outcome,
                    ev.correlation_id,
                    json.dumps(redact_dict(ev.event_metadata), separators=(",", ":")),
                ]
            )
        return out.getvalue().encode("utf-8")
    if fmt == "json":
        payload = [
            {
                **ev.to_dict(),
                "metadata": redact_dict(ev.event_metadata),
            }
            for ev in rows
        ]
        return json.dumps({"items": payload}, indent=2).encode("utf-8")
    if fmt == "cef":
        return "\n".join(format_cef_event(ev) for ev in rows).encode("utf-8")
    if fmt == "pdf":
        return _build_pdf_report(rows, tenant_id=tenant_id)
    raise ValidationFailed(f"unsupported export format '{fmt}'")


def create_audit_export(
    ctx: PlatformContext,
    p: Principal,
    *,
    format: str,
    category: str | None = None,
    severity: str | None = None,
    outcome: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    schedule_cron: str | None = None,
) -> dict[str, Any]:
    authorize(p, "audit.export")
    fmt = format.lower().strip()
    if fmt not in ALLOWED_FORMATS:
        raise ValidationFailed("export format must be csv, pdf, json, or cef")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        q = _build_event_query(
            category=category,
            severity=severity,
            outcome=outcome,
            date_from=date_from,
            date_to=date_to,
        )
        rows = s.scalars(q.order_by(SecurityEvent.occurred_at.desc()).limit(MAX_EXPORT_ROWS)).all()
        content = _render_export_bytes(fmt, rows, p.tenant_id)
        now = _now()
        exp = SecurityAuditExport(
            tenant_id=p.tenant_id,
            requested_by=p.user_id,
            format=fmt,
            filters_json={
                "category": category,
                "severity": severity,
                "outcome": outcome,
                "date_from": date_from.isoformat() if date_from else None,
                "date_to": date_to.isoformat() if date_to else None,
            },
            status="completed",
            row_count=len(rows),
            content_bytes=content,
            schedule_cron=schedule_cron.strip()[:64] if schedule_cron else None,
            last_run_at=now if schedule_cron else None,
            completed_at=now,
        )
        s.add(exp)
        s.flush()
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="security.export.generated",
            resource_kind="security_audit_export",
            resource_id=exp.id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"format": fmt, "row_count": len(rows)},
        )
        return exp.metadata_dict()


def list_audit_exports(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "audit.export")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(SecurityAuditExport).order_by(SecurityAuditExport.created_at.desc()).limit(50)
        ).all()
        return {"items": [r.metadata_dict() for r in rows]}


def download_audit_export(
    ctx: PlatformContext, p: Principal, export_id: uuid.UUID
) -> tuple[str, bytes]:
    authorize(p, "audit.export")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        exp = s.get(SecurityAuditExport, export_id)
        if exp is None or exp.content_bytes is None:
            raise NotFound("audit export not found")
        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="security.export.downloaded",
            resource_kind="security_audit_export",
            resource_id=exp.id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"format": exp.format},
        )
        return exp.format, exp.content_bytes


def run_scheduled_exports_for_tenant(
    ctx: PlatformContext, tenant_id: uuid.UUID, *, actor_id: uuid.UUID | None = None
) -> int:
    """Execute all scheduled audit export templates for a tenant (used by worker & API)."""
    ran = 0
    now = _now()
    with tenant_session(tenant_id, ctx.engine, actor_id) as s:
        templates = s.scalars(
            select(SecurityAuditExport).where(SecurityAuditExport.schedule_cron.is_not(None))
        ).all()
        for tpl in templates:
            flt = dict(tpl.filters_json or {})
            q = _build_event_query(
                category=flt.get("category"),
                severity=flt.get("severity"),
                outcome=flt.get("outcome"),
            )
            rows = s.scalars(
                q.order_by(SecurityEvent.occurred_at.desc()).limit(MAX_EXPORT_ROWS)
            ).all()
            tpl.content_bytes = _render_export_bytes(tpl.format, rows, tenant_id)
            tpl.row_count = len(rows)
            tpl.last_run_at = now
            tpl.completed_at = now
            ran += 1
        s.flush()
    return ran


def run_scheduled_exports(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    """Execute all scheduled audit export templates for the caller's tenant."""
    authorize(p, "audit.export")
    ran = run_scheduled_exports_for_tenant(ctx, p.tenant_id, actor_id=p.user_id)
    return {"executed": ran}
