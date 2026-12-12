"""Provider-independent SIEM webhook subscriptions, CEF/JSON formatting, HMAC, and retries."""

from __future__ import annotations

import ipaddress
import json
import logging
import secrets
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from trust.modules.forms.enterprise import _validate_webhook_url, resolve_and_pin_webhook_target
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.integrations.service import sign_webhook_payload
from trust.platform.security_audit.models import SecurityEvent, SiemDelivery, SiemSubscription
from trust.platform.security_audit.redaction import redact_dict
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, ValidationFailed

log = logging.getLogger("trust.security_audit.siem")

SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
CEF_SEVERITY_MAP = {"info": 2, "low": 3, "medium": 5, "high": 8, "critical": 10}


def _now() -> datetime:
    return datetime.now(UTC)


def format_cef_event(event: SecurityEvent) -> str:
    sev = CEF_SEVERITY_MAP.get(event.severity, 3)
    safe_meta = redact_dict(event.event_metadata)
    ext_parts = [
        f"rt={int(event.occurred_at.timestamp() * 1000)}",
        f"cat={event.category}",
        f"outcome={event.outcome}",
        f"cs1={event.correlation_id}",
        "cs1Label=CorrelationId",
    ]
    if event.actor_id:
        ext_parts.append(f"suid={event.actor_id}")
    if event.ip_address:
        ext_parts.append(f"src={event.ip_address}")
    if safe_meta:
        ext_parts.append(f"msg={json.dumps(safe_meta, separators=(',', ':'))}")
    return f"CEF:0|Rooman|Trust|1.0|{event.action}|{event.resource_kind}|{sev}|{' '.join(ext_parts)}"


def _build_siem_payload(sub: SiemSubscription, event: SecurityEvent) -> tuple[str, dict[str, Any]]:
    payload_dict: dict[str, Any] = {
        "schema": "rooman.trust.security_event.v1",
        "event_id": str(event.id),
        "occurred_at": event.occurred_at.isoformat(),
        "category": event.category,
        "action": event.action,
        "severity": event.severity,
        "actor_id": str(event.actor_id) if event.actor_id else None,
        "actor_kind": event.actor_kind,
        "resource_kind": event.resource_kind,
        "resource_id": event.resource_id,
        "outcome": event.outcome,
        "ip_address": event.ip_address,
        "correlation_id": event.correlation_id,
        "metadata": redact_dict(event.event_metadata),
        "event_hash": event.event_hash,
    }
    if sub.format == "cef":
        cef_line = format_cef_event(event)
        payload_dict["cef"] = cef_line
        return cef_line, payload_dict
    return json.dumps(payload_dict, separators=(",", ":"), sort_keys=True), payload_dict


def create_siem_subscription(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    url: str,
    format: str = "json",
    event_categories: list[str] | None = None,
    min_severity: str = "info",
    retention_days: int = 90,
) -> dict[str, Any]:
    authorize(p, "integration.manage")
    if format not in ("json", "cef"):
        raise ValidationFailed("SIEM format must be 'json' or 'cef'")
    if min_severity not in SEVERITY_RANK:
        raise ValidationFailed("invalid min_severity")
    cleaned_url = url.strip()
    _validate_webhook_url(cleaned_url, env=ctx.settings.env)
    host = (urlparse(cleaned_url).hostname or "").strip("[]").lower()
    if host in ("localhost", "localhost.localdomain"):
        raise ValidationFailed("SIEM webhook URL cannot target localhost")
    try:
        ip_obj = ipaddress.ip_address(host)
        if ip_obj.is_private or ip_obj.is_loopback or ip_obj.is_link_local or ip_obj.is_reserved:
            raise ValidationFailed("SIEM webhook URL cannot target private or loopback IPs")
    except ValueError:
        pass
    secret_hmac = f"siemsec_{secrets.token_hex(24)}"
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = SiemSubscription(
            tenant_id=p.tenant_id,
            name=name.strip()[:120],
            url=cleaned_url,
            format=format,
            secret_hmac=secret_hmac,
            event_categories=sorted({c.strip() for c in (event_categories or []) if c.strip()}),
            min_severity=min_severity,
            retention_days=max(7, min(retention_days, 3650)),
            created_by=p.user_id,
        )
        s.add(sub)
        s.flush()
        out = sub.metadata_dict()
        out["secret_hmac"] = secret_hmac
        return out


def list_siem_subscriptions(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    authorize(p, "audit.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(SiemSubscription).order_by(SiemSubscription.created_at.desc())
        ).all()
        return {"items": [r.metadata_dict() for r in rows]}


def delete_siem_subscription(
    ctx: PlatformContext, p: Principal, sub_id: uuid.UUID
) -> dict[str, Any]:
    authorize(p, "integration.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(SiemSubscription, sub_id)
        if sub is None:
            raise NotFound("SIEM subscription not found")
        s.execute(delete(SiemSubscription).where(SiemSubscription.id == sub_id))
        return {"deleted": True}


def _send_siem_delivery(
    sub: SiemSubscription,
    delivery: SiemDelivery,
    payload_dict: dict[str, Any],
    *,
    env: str,
    transport: httpx.BaseTransport | None = None,
) -> None:
    now = _now()
    delivery.attempts += 1
    try:
        headers = {
            "Content-Type": "text/plain" if sub.format == "cef" else "application/json",
            "X-Rooman-Signature": delivery.signature,
            "X-Rooman-Timestamp": str(delivery.timestamp_epoch),
            "X-Rooman-Event-Id": str(delivery.event_id),
            "Idempotency-Key": delivery.idempotency_key,
        }
        if transport is not None:
            with httpx.Client(
                transport=transport,
                timeout=5.0,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                resp = client.post(sub.url, content=delivery.payload_text, headers=headers)
        else:
            pinned_url, host_header, _ip = resolve_and_pin_webhook_target(
                sub.url, env=env
            )
            headers["Host"] = host_header
            with httpx.Client(
                timeout=5.0,
                follow_redirects=False,
                trust_env=False,
                verify=True,
            ) as client:
                resp = client.post(
                    pinned_url,
                    content=delivery.payload_text,
                    headers=headers,
                    extensions={"sni_hostname": host_header},
                )
        delivery.last_status_code = resp.status_code
        if 200 <= resp.status_code < 300:
            delivery.status = "delivered"
            delivery.delivered_at = now
            delivery.last_error = None
            delivery.next_retry_at = None
        else:
            raise RuntimeError(f"HTTP {resp.status_code}")
    except Exception as exc:  # noqa: BLE001
        log.warning("siem_delivery_failed: %s", type(exc).__name__)
        delivery.status = "failed" if delivery.attempts < 5 else "dead_letter"
        delivery.last_error = f"{type(exc).__name__}: {str(exc)[:400]}"
        backoff_sec = min(3600, (2**delivery.attempts) * 30)
        delivery.next_retry_at = now + timedelta(seconds=backoff_sec)


def dispatch_siem_for_event(
    s: Session,
    ctx: PlatformContext,
    event: SecurityEvent,
    *,
    transport: httpx.BaseTransport | None = None,
) -> int:
    subs = s.scalars(
        select(SiemSubscription).where(SiemSubscription.active.is_(True))
    ).all()
    count = 0
    for sub in subs:
        if sub.event_categories and event.category not in sub.event_categories:
            continue
        if SEVERITY_RANK.get(event.severity, 0) < SEVERITY_RANK.get(sub.min_severity, 0):
            continue
        idem_key = f"{sub.id}:{event.id}"
        existing = s.scalar(
            select(SiemDelivery).where(
                SiemDelivery.subscription_id == sub.id,
                SiemDelivery.idempotency_key == idem_key,
            )
        )
        if existing is not None:
            continue
        payload_text, payload_dict = _build_siem_payload(sub, event)
        ts_epoch = int(time.time())
        sig = sign_webhook_payload(sub.secret_hmac, ts_epoch, str(event.id), payload_dict)
        delivery = SiemDelivery(
            tenant_id=event.tenant_id,
            subscription_id=sub.id,
            event_id=event.id,
            idempotency_key=idem_key,
            payload_text=payload_text,
            signature=sig,
            timestamp_epoch=ts_epoch,
            status="pending",
        )
        s.add(delivery)
        s.flush()
        _send_siem_delivery(
            sub,
            delivery,
            payload_dict,
            env=ctx.settings.env,
            transport=transport,
        )
        count += 1
    s.flush()
    return count


def list_siem_deliveries(
    ctx: PlatformContext, p: Principal, *, limit: int = 50
) -> dict[str, Any]:
    authorize(p, "audit.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(SiemDelivery)
            .order_by(SiemDelivery.created_at.desc())
            .limit(min(limit, 200))
        ).all()
        return {"items": [r.to_dict() for r in rows]}


def retry_siem_deliveries(
    ctx: PlatformContext,
    p: Principal,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    authorize(p, "integration.manage")
    retried = 0
    delivered = 0
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(SiemDelivery).where(
                SiemDelivery.status == "failed", SiemDelivery.attempts < 5
            )
        ).all()
        for d in rows:
            sub = s.get(SiemSubscription, d.subscription_id)
            ev = s.get(SecurityEvent, d.event_id)
            if sub is None or ev is None or not sub.active:
                continue
            retried += 1
            _, payload_dict = _build_siem_payload(sub, ev)
            _send_siem_delivery(
                sub,
                d,
                payload_dict,
                env=ctx.settings.env,
                transport=transport,
            )
            if d.status == "delivered":
                delivered += 1
        s.flush()
    return {"retried": retried, "delivered": delivered}
