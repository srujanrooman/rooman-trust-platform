"""Forms analytics, Kanban transitions, conversion tracking, and custom/scheduled reports."""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from trust.modules.forms._common import InvalidTransition, audit_event, check_perm, now_utc
from trust.modules.forms.enterprise import export_submissions_csv
from trust.modules.forms.models import (
    Form,
    FormReport,
    FormSubmission,
    FormViewEvent,
)
from trust.modules.forms.submissions import review_submission
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.mailer import Email
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed


def get_forms_analytics(
    ctx: PlatformContext,
    p: Principal,
    *,
    form_id: uuid.UUID | None = None,
    days: int = 30,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.read")
    cutoff = now_utc() - timedelta(days=max(1, min(days, 365)))

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub_q = select(FormSubmission).where(FormSubmission.created_at >= cutoff)
        ev_q = select(FormViewEvent).where(FormViewEvent.created_at >= cutoff)
        if form_id is not None:
            sub_q = sub_q.where(FormSubmission.form_id == form_id)
            ev_q = ev_q.where(FormViewEvent.form_id == form_id)

        subs = list(s.execute(sub_q).scalars())
        events = list(s.execute(ev_q).scalars())

        by_status = Counter(sub.status for sub in subs)
        daily: dict[str, int] = defaultdict(int)
        for sub in subs:
            daily[sub.created_at.date().isoformat()] += 1

        ev_counts = Counter(ev.event_type for ev in events)
        utm_counts = Counter(
            ev.utm_source for ev in events if ev.utm_source and ev.event_type == "view"
        )
        views = ev_counts.get("view", 0)
        submitted = sum(1 for sub in subs if sub.status != "draft")
        conversion_rate = round((submitted / views) * 100.0, 2) if views > 0 else 0.0

        return {
            "days": days,
            "total_submissions": len(subs),
            "submitted_count": submitted,
            "total_views": views,
            "total_starts": ev_counts.get("start", 0),
            "conversion_rate_pct": conversion_rate,
            "by_status": dict(by_status),
            "daily_trends": [{"date": d, "count": daily[d]} for d in sorted(daily)],
            "utm_sources": dict(utm_counts),
        }


def move_submission_kanban_stage(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    to_status: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Transition submission status from Kanban board drag-and-drop."""
    if to_status in ("accepted", "rejected", "returned_for_changes"):
        return review_submission(ctx, p, submission_id, decision=to_status, reason=reason)
    raise InvalidTransition(f"Kanban cannot transition directly to '{to_status}'")


def create_form_report(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    report_type: str = "list",
    form_id: uuid.UUID | None = None,
    filters: dict[str, Any] | None = None,
    group_by: str | None = None,
    schedule_cron: str | None = None,
    recipients: list[str] | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.read")
    if report_type not in ("list", "kanban", "summary"):
        raise ValidationFailed("report_type must be list, kanban, or summary")
    if not name.strip():
        raise ValidationFailed("report name is required")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if form_id is not None and s.get(Form, form_id) is None:
            raise NotFound("form not found")
        rep = FormReport(
            tenant_id=p.tenant_id,
            form_id=form_id,
            name=name.strip()[:160],
            report_type=report_type,
            filters=dict(filters or {}),
            group_by=group_by.strip()[:80] if group_by else None,
            schedule_cron=schedule_cron.strip()[:64] if schedule_cron else None,
            recipients=[r.strip().lower() for r in (recipients or []) if "@" in r][:20],
            created_by=p.user_id,
        )
        s.add(rep)
        s.flush()
        audit_event(s, p, "form.report.created", "form_report", rep.id, {"name": rep.name})
        return _report_view(rep)


def list_form_reports(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = list(
            s.execute(
                select(FormReport).order_by(FormReport.created_at.desc()).limit(100)
            ).scalars()
        )
        return [_report_view(r) for r in rows]


def run_form_report(
    ctx: PlatformContext, p: Principal, report_id: uuid.UUID, *, deliver_email: bool = False
) -> dict[str, Any]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rep = s.get(FormReport, report_id)
        if rep is None:
            raise NotFound("report not found")
        rep_form_id = rep.form_id
        rep_status = (rep.filters or {}).get("status")
        rep_q = (rep.filters or {}).get("q")
        rep_name = rep.name
        rep_recipients = list(rep.recipients or [])
        rep.last_run_at = now_utc()

    csv_bytes = export_submissions_csv(ctx, p, form_id=rep_form_id, status=rep_status, q=rep_q)
    delivered_to: list[str] = []
    if deliver_email and rep_recipients:
        for rcpt in rep_recipients:
            ctx.mailer.send(
                Email(
                    to=rcpt,
                    subject=f"[Rooman Forms] Scheduled Report: {rep_name}",
                    body=f"Report '{rep_name}' generated.\n\n{csv_bytes.decode('utf-8')[:4000]}",
                )
            )
            delivered_to.append(rcpt)
    return {
        "report_id": str(report_id),
        "name": rep_name,
        "csv_bytes": len(csv_bytes),
        "delivered_to": delivered_to,
        "preview": csv_bytes.decode("utf-8")[:2000],
    }


def _report_view(r: FormReport) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "form_id": str(r.form_id) if r.form_id else None,
        "name": r.name,
        "report_type": r.report_type,
        "filters": dict(r.filters or {}),
        "group_by": r.group_by,
        "schedule_cron": r.schedule_cron,
        "recipients": list(r.recipients or []),
        "last_run_at": r.last_run_at.isoformat() if r.last_run_at else None,
        "created_at": r.created_at.isoformat(),
    }


def record_public_view_event(
    ctx: PlatformContext,
    tenant_id: uuid.UUID,
    form_id: uuid.UUID,
    *,
    event_type: str = "view",
    utm_source: str | None = None,
    utm_campaign: str | None = None,
) -> None:
    if event_type not in ("view", "start", "submit"):
        return
    with tenant_session(tenant_id, ctx.engine, None) as s:
        s.add(
            FormViewEvent(
                tenant_id=tenant_id,
                form_id=form_id,
                event_type=event_type,
                utm_source=utm_source[:120] if utm_source else None,
                utm_campaign=utm_campaign[:120] if utm_campaign else None,
            )
        )
