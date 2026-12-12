"""Centralized hash-chained SecurityEvent recording, filtering, and Security Dashboard."""

from __future__ import annotations

import hashlib
import json
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from trust.modules.vault.models import VaultItem, VaultRotationJob
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.enterprise_identity.models import DirectoryConnection, DirectorySyncRun
from trust.platform.security_audit.alerts import dispatch_alerts_for_event
from trust.platform.security_audit.models import (
    SecurityEvent,
    SecurityNotificationDelivery,
    SiemDelivery,
    SiemSubscription,
)
from trust.platform.security_audit.redaction import redact_dict
from trust.platform.security_audit.siem import dispatch_siem_for_event
from trust.shared.db import tenant_session
from trust.shared.errors import ValidationFailed

ALLOWED_SEVERITIES = frozenset({"info", "low", "medium", "high", "critical"})


def _now() -> datetime:
    return datetime.now(UTC)


def _compute_event_hash(
    *,
    prev_hash: str | None,
    tenant_id: uuid.UUID,
    occurred_at_iso: str,
    category: str,
    action: str,
    severity: str,
    resource_kind: str,
    resource_id: str | None,
    outcome: str,
    correlation_id: str,
    metadata: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {
            "prev_hash": prev_hash,
            "tenant_id": str(tenant_id),
            "occurred_at": occurred_at_iso,
            "category": category,
            "action": action,
            "severity": severity,
            "resource_kind": resource_kind,
            "resource_id": resource_id,
            "outcome": outcome,
            "correlation_id": correlation_id,
            "metadata": metadata,
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def record_security_event(
    s: Session,
    ctx: PlatformContext,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    actor_kind: str = "human",
    category: str,
    action: str,
    severity: str = "info",
    resource_kind: str,
    resource_id: str | None = None,
    outcome: str = "ok",
    ip_address: str | None = None,
    user_agent: str | None = None,
    correlation_id: str,
    metadata: dict[str, Any] | None = None,
    retention_days: int = 365,
    siem_transport: httpx.BaseTransport | None = None,
) -> SecurityEvent:
    sev = severity if severity in ALLOWED_SEVERITIES else "info"
    now = _now()
    safe_meta = redact_dict(metadata)
    # Serialize hash-chain head reads per tenant to prevent concurrent chain forks.
    s.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:tid))"),
        {"tid": str(tenant_id)},
    )
    prev = s.scalar(
        select(SecurityEvent.event_hash)
        .order_by(SecurityEvent.occurred_at.desc(), SecurityEvent.id.desc())
        .limit(1)
    )
    ev_hash = _compute_event_hash(
        prev_hash=prev,
        tenant_id=tenant_id,
        occurred_at_iso=now.isoformat(),
        category=category,
        action=action,
        severity=sev,
        resource_kind=resource_kind,
        resource_id=resource_id,
        outcome=outcome,
        correlation_id=correlation_id,
        metadata=safe_meta,
    )
    ev = SecurityEvent(
        tenant_id=tenant_id,
        occurred_at=now,
        actor_id=actor_id,
        actor_kind=actor_kind,
        category=category,
        action=action,
        severity=sev,
        resource_kind=resource_kind,
        resource_id=resource_id,
        outcome=outcome,
        ip_address=ip_address[:64] if ip_address else None,
        user_agent=user_agent[:255] if user_agent else None,
        correlation_id=correlation_id,
        event_metadata=safe_meta,
        prev_hash=prev,
        event_hash=ev_hash,
        retention_until=now + timedelta(days=max(7, retention_days)),
    )
    s.add(ev)
    s.flush()
    dispatch_alerts_for_event(s, ctx, ev)
    dispatch_siem_for_event(s, ctx, ev, transport=siem_transport)
    return ev


def emit_security_event(
    ctx: PlatformContext,
    *,
    tenant_id: uuid.UUID,
    actor_id: uuid.UUID | None,
    actor_kind: str = "human",
    category: str,
    action: str,
    severity: str = "info",
    resource_kind: str,
    resource_id: str | None = None,
    outcome: str = "ok",
    ip_address: str | None = None,
    user_agent: str | None = None,
    correlation_id: str,
    metadata: dict[str, Any] | None = None,
    siem_transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    with tenant_session(tenant_id, ctx.engine, actor_id) as s:
        ev = record_security_event(
            s,
            ctx,
            tenant_id=tenant_id,
            actor_id=actor_id,
            actor_kind=actor_kind,
            category=category,
            action=action,
            severity=severity,
            resource_kind=resource_kind,
            resource_id=resource_id,
            outcome=outcome,
            ip_address=ip_address,
            user_agent=user_agent,
            correlation_id=correlation_id,
            metadata=metadata,
            siem_transport=siem_transport,
        )
        return ev.to_dict()


def _build_event_query(
    *,
    user_id: uuid.UUID | None = None,
    category: str | None = None,
    action: str | None = None,
    resource_kind: str | None = None,
    outcome: str | None = None,
    severity: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
) -> Any:
    q = select(SecurityEvent)
    if user_id is not None:
        q = q.where(SecurityEvent.actor_id == user_id)
    if category:
        q = q.where(SecurityEvent.category == category)
    if action:
        q = q.where(SecurityEvent.action == action)
    if resource_kind:
        q = q.where(SecurityEvent.resource_kind == resource_kind)
    if outcome:
        q = q.where(SecurityEvent.outcome == outcome)
    if severity:
        if severity not in ALLOWED_SEVERITIES:
            raise ValidationFailed(f"invalid severity '{severity}'")
        q = q.where(SecurityEvent.severity == severity)
    if date_from is not None:
        q = q.where(SecurityEvent.occurred_at >= date_from)
    if date_to is not None:
        q = q.where(SecurityEvent.occurred_at <= date_to)
    return q


def list_security_events(
    ctx: PlatformContext,
    p: Principal,
    *,
    user_id: uuid.UUID | None = None,
    category: str | None = None,
    action: str | None = None,
    resource_kind: str | None = None,
    outcome: str | None = None,
    severity: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    authorize(p, "audit.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        base_q = _build_event_query(
            user_id=user_id,
            category=category,
            action=action,
            resource_kind=resource_kind,
            outcome=outcome,
            severity=severity,
            date_from=date_from,
            date_to=date_to,
        )
        total = s.scalar(select(func.count()).select_from(base_q.subquery())) or 0
        rows = s.scalars(
            base_q.order_by(SecurityEvent.occurred_at.desc(), SecurityEvent.id.desc())
            .limit(min(limit, 200))
            .offset(max(0, offset))
        ).all()
        return {
            "total": int(total),
            "items": [r.to_dict() for r in rows],
        }


def verify_security_event_chain(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "audit.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(SecurityEvent).order_by(SecurityEvent.occurred_at.asc(), SecurityEvent.id.asc())
        ).all()
        expected_prev: str | None = None
        for r in rows:
            if r.prev_hash != expected_prev:
                return {"valid": False, "checked": len(rows), "broken_event_id": str(r.id)}
            recomputed = _compute_event_hash(
                prev_hash=r.prev_hash,
                tenant_id=r.tenant_id,
                occurred_at_iso=r.occurred_at.isoformat(),
                category=r.category,
                action=r.action,
                severity=r.severity,
                resource_kind=r.resource_kind,
                resource_id=r.resource_id,
                outcome=r.outcome,
                correlation_id=r.correlation_id,
                metadata=dict(r.event_metadata or {}),
            )
            if r.event_hash != recomputed:
                return {"valid": False, "checked": len(rows), "broken_event_id": str(r.id)}
            expected_prev = r.event_hash
        return {"valid": True, "checked": len(rows)}


def get_security_dashboard(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "audit.read")
    now = _now()
    seven_days_ago = now - timedelta(days=7)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        recent_events = s.scalars(
            select(SecurityEvent)
            .order_by(SecurityEvent.occurred_at.desc(), SecurityEvent.id.desc())
            .limit(20)
        ).all()
        week_events = s.scalars(
            select(SecurityEvent).where(SecurityEvent.occurred_at >= seven_days_ago)
        ).all()

        critical_high_alerts = [
            e.to_dict() for e in recent_events if e.severity in ("critical", "high")
        ][:10]

        day_counts: Counter[str] = Counter()
        failed_auth_counts: Counter[str] = Counter()
        policy_violations = 0
        for ev in week_events:
            day = ev.occurred_at.date().isoformat()
            day_counts[day] += 1
            if ev.category in ("auth", "mfa") and ev.outcome != "ok":
                failed_auth_counts[day] += 1
            if "policy" in ev.action and ev.outcome != "ok":
                policy_violations += 1

        rotation_failures = (
            s.scalar(
                select(func.count())
                .select_from(VaultRotationJob)
                .where(VaultRotationJob.status == "failed")
            )
            or 0
        )
        weak_or_breached = (
            s.scalar(
                select(func.count())
                .select_from(VaultItem)
                .where(
                    VaultItem.status == "active",
                    (VaultItem.is_weak.is_(True)) | (VaultItem.is_breached.is_(True)),
                )
            )
            or 0
        )

        dirs = s.scalars(select(DirectoryConnection)).all()
        dir_runs = s.scalars(
            select(DirectorySyncRun).order_by(DirectorySyncRun.started_at.desc()).limit(10)
        ).all()

        notif_sent = (
            s.scalar(
                select(func.count())
                .select_from(SecurityNotificationDelivery)
                .where(SecurityNotificationDelivery.status == "sent")
            )
            or 0
        )
        notif_failed = (
            s.scalar(
                select(func.count())
                .select_from(SecurityNotificationDelivery)
                .where(SecurityNotificationDelivery.status == "failed")
            )
            or 0
        )

        siem_subs = s.scalars(select(SiemSubscription)).all()
        siem_delivered = (
            s.scalar(
                select(func.count())
                .select_from(SiemDelivery)
                .where(SiemDelivery.status == "delivered")
            )
            or 0
        )
        siem_failed = (
            s.scalar(
                select(func.count())
                .select_from(SiemDelivery)
                .where(SiemDelivery.status.in_(("failed", "dead_letter")))
            )
            or 0
        )

        return {
            "summary": {
                "total_events_7d": len(week_events),
                "critical_high_count": sum(
                    1 for e in week_events if e.severity in ("critical", "high")
                ),
                "failed_auth_7d": sum(failed_auth_counts.values()),
                "policy_violations_7d": policy_violations,
                "rotation_failures": int(rotation_failures),
                "weak_or_breached_items": int(weak_or_breached),
            },
            "audit_trends": [
                {"date": d, "total": day_counts[d], "failed_auth": failed_auth_counts[d]}
                for d in sorted(day_counts.keys())
            ],
            "critical_high_alerts": critical_high_alerts,
            "recent_events": [e.to_dict() for e in recent_events],
            "directory_health": {
                "connections": len(dirs),
                "healthy": sum(1 for d in dirs if d.last_sync_status == "succeeded"),
                "failed": sum(1 for d in dirs if d.last_sync_status == "failed"),
                "recent_runs": [r.to_dict() for r in dir_runs[:5]],
            },
            "notifications": {"sent": int(notif_sent), "failed": int(notif_failed)},
            "siem": {
                "active_subscriptions": sum(1 for sub in siem_subs if sub.active),
                "delivered": int(siem_delivered),
                "failed": int(siem_failed),
            },
        }
