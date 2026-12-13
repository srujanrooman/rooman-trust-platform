"""Reusable platform integration framework: API keys, signed webhooks, replay protection, and field mapping."""

from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.integrations.models import (
    PlatformApiKey,
    PlatformIntegrationWebhook,
    PlatformWebhookDelivery,
)
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, NotFound, Unauthenticated, ValidationFailed
from trust.shared.http_security import (
    enforce_delivery_policy as _enforce_delivery_policy,
)
from trust.shared.http_security import (
    resolve_and_pin_webhook_target,
)
from trust.shared.http_security import (
    validate_webhook_url as _validate_webhook_url,
)


def now_utc() -> datetime:
    return datetime.now(UTC)


def check_perm(ctx: PlatformContext, p: Principal, perm: str) -> None:
    del ctx
    authorize(p, perm)


def audit_event(
    session: Session,
    p: Principal,
    action: str,
    resource_kind: str,
    resource_id: uuid.UUID | None,
    metadata: dict[str, Any] | None = None,
) -> None:
    record_tenant_event(
        session,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=action,
        resource_kind=resource_kind,
        resource_id=resource_id,
        outcome="ok",
        correlation_id=p.correlation_id,
        metadata=metadata,
    )


ALLOWED_API_SCOPES = frozenset(
    {
        "forms.read",
        "forms.write",
        "submissions.read",
        "submissions.write",
        "integrations.manage",
        "contracts.read",
        "vault.read_meta",
        "vault.workload_sync",
    }
)
ALLOWED_PRODUCTS = frozenset({"forms", "contracts", "vendors", "sign", "platform", "vault"})


def _hash_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def sign_webhook_payload(
    secret: str, timestamp_epoch: int, event_id: str, payload: dict[str, Any]
) -> str:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    signed_content = f"{timestamp_epoch}.{event_id}.{body}".encode()
    return hmac.new(secret.encode("utf-8"), signed_content, hashlib.sha256).hexdigest()


def verify_signed_webhook(
    secret: str,
    timestamp_epoch: int,
    event_id: str,
    payload: dict[str, Any],
    signature: str,
    *,
    max_age_seconds: int = 300,
    now_epoch: int | None = None,
) -> bool:
    current = now_epoch if now_epoch is not None else int(time.time())
    if abs(current - timestamp_epoch) > max_age_seconds:
        return False
    expected = sign_webhook_payload(secret, timestamp_epoch, event_id, payload)
    return hmac.compare_digest(expected, signature)


def apply_field_mapping(payload: dict[str, Any], mapping: dict[str, Any]) -> dict[str, Any]:
    if not mapping:
        return payload
    mapped: dict[str, Any] = {}
    for target_key, source_path in mapping.items():
        if not isinstance(source_path, str):
            continue
        cur: Any = payload
        for part in source_path.split("."):
            if isinstance(cur, dict) and part in cur:
                cur = cur[part]
            else:
                cur = None
                break
        mapped[str(target_key)] = cur
    return mapped


def create_api_key(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    scopes: list[str],
    expires_at: datetime | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    clean_name = name.strip()
    if not clean_name:
        raise ValidationFailed("API key name is required")
    invalid = [s for s in scopes if s not in ALLOWED_API_SCOPES]
    if invalid or not scopes:
        raise ValidationFailed(f"invalid or empty scopes: {invalid}")

    raw_key = f"rtk_{p.tenant_id.hex}.{secrets.token_urlsafe(24)}"
    prefix = raw_key[:14]
    key_hash = _hash_key(raw_key)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        row = PlatformApiKey(
            tenant_id=p.tenant_id,
            name=clean_name[:120],
            key_prefix=prefix,
            key_hash=key_hash,
            scopes=list(dict.fromkeys(scopes)),
            active=True,
            expires_at=expires_at,
            created_by=p.user_id,
        )
        db.add(row)
        db.flush()
        audit_event(
            db,
            p,
            "platform.api_key.created",
            "platform_api_key",
            row.id,
            {"name": row.name, "scopes": row.scopes, "prefix": prefix},
        )
        return {
            "id": str(row.id),
            "name": row.name,
            "key_prefix": row.key_prefix,
            "api_key": raw_key,
            "scopes": row.scopes,
            "active": row.active,
            "expires_at": row.expires_at.isoformat() if row.expires_at else None,
            "created_at": row.created_at.isoformat(),
        }


def list_api_keys(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        rows = db.scalars(select(PlatformApiKey).order_by(PlatformApiKey.created_at.desc())).all()
        return [
            {
                "id": str(r.id),
                "name": r.name,
                "key_prefix": r.key_prefix,
                "scopes": r.scopes,
                "active": r.active,
                "expires_at": r.expires_at.isoformat() if r.expires_at else None,
                "last_used_at": r.last_used_at.isoformat() if r.last_used_at else None,
                "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]


def revoke_api_key(ctx: PlatformContext, p: Principal, key_id: uuid.UUID) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        row = db.get(PlatformApiKey, key_id)
        if row is None:
            raise NotFound("API key not found")
        row.active = False
        row.revoked_at = now_utc()
        audit_event(db, p, "platform.api_key.revoked", "platform_api_key", row.id, {})
        return {"id": str(row.id), "active": False, "revoked_at": row.revoked_at.isoformat()}


def authenticate_api_key(
    ctx: PlatformContext, raw_key: str | None, required_scope: str
) -> tuple[uuid.UUID, PlatformApiKey]:
    if not raw_key or not raw_key.startswith("rtk_") or "." not in raw_key:
        raise Unauthenticated("valid X-API-Key header required")
    clean = raw_key.strip()
    tid_hex = clean.split(".", 1)[0].removeprefix("rtk_")
    try:
        tenant_id = uuid.UUID(tid_hex)
    except ValueError as exc:
        raise Unauthenticated("invalid API key format") from exc
    key_hash = _hash_key(clean)
    with tenant_session(tenant_id, ctx.engine, None) as db:
        row = db.scalar(select(PlatformApiKey).where(PlatformApiKey.key_hash == key_hash))
        if row is None or not row.active or row.revoked_at is not None:
            raise Unauthenticated("invalid or revoked API key")
        if row.expires_at and row.expires_at < datetime.now(UTC):
            raise Unauthenticated("API key expired")
        if required_scope not in (row.scopes or []):
            raise Forbidden(f"API key lacks required scope '{required_scope}'")
        row.last_used_at = now_utc()
        db.flush()
        db.expunge(row)
        return row.tenant_id, row


def create_integration_webhook(
    ctx: PlatformContext,
    p: Principal,
    *,
    product: str,
    name: str,
    url: str,
    events: list[str],
    field_mapping: dict[str, Any] | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    if product not in ALLOWED_PRODUCTS:
        raise ValidationFailed(f"unsupported product '{product}'")
    _validate_webhook_url(url, env=ctx.settings.env)
    clean_name = name.strip()
    if not clean_name:
        raise ValidationFailed("webhook name is required")
    secret = secrets.token_hex(32)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        wh = PlatformIntegrationWebhook(
            tenant_id=p.tenant_id,
            product=product,
            name=clean_name[:120],
            url=url.strip(),
            secret_hmac=secret,
            events=events or ["form.submission.submitted"],
            field_mapping=field_mapping or {},
            active=True,
            created_by=p.user_id,
        )
        db.add(wh)
        db.flush()
        audit_event(
            db,
            p,
            "platform.webhook.created",
            "platform_integration_webhook",
            wh.id,
            {"product": product, "name": wh.name, "url": wh.url},
        )
        return {
            "id": str(wh.id),
            "product": wh.product,
            "name": wh.name,
            "url": wh.url,
            "events": wh.events,
            "field_mapping": wh.field_mapping,
            "active": wh.active,
            "secret_hmac": secret,
            "created_at": wh.created_at.isoformat(),
        }


def list_integration_webhooks(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        rows = db.scalars(
            select(PlatformIntegrationWebhook).order_by(
                PlatformIntegrationWebhook.created_at.desc()
            )
        ).all()
        return [
            {
                "id": str(w.id),
                "product": w.product,
                "name": w.name,
                "url": w.url,
                "events": w.events,
                "field_mapping": w.field_mapping,
                "active": w.active,
                "created_at": w.created_at.isoformat(),
            }
            for w in rows
        ]


def dispatch_integration_webhooks(
    db: Session,
    tenant_id: uuid.UUID,
    *,
    product: str,
    event_type: str,
    raw_payload: dict[str, Any],
    env: str = "production",
) -> list[dict[str, Any]]:
    hooks = db.scalars(
        select(PlatformIntegrationWebhook).where(
            PlatformIntegrationWebhook.tenant_id == tenant_id,
            PlatformIntegrationWebhook.product == product,
            PlatformIntegrationWebhook.active.is_(True),
        )
    ).all()
    deliveries: list[dict[str, Any]] = []
    for wh in hooks:
        if wh.events and event_type not in wh.events:
            continue
        event_id = f"evt_{uuid.uuid4().hex}"
        ts_epoch = int(time.time())
        mapped = apply_field_mapping(raw_payload, wh.field_mapping or {})
        sig = sign_webhook_payload(wh.secret_hmac, ts_epoch, event_id, mapped)
        delivery = PlatformWebhookDelivery(
            tenant_id=tenant_id,
            webhook_id=wh.id,
            event_id=event_id,
            event_type=event_type,
            payload=mapped,
            signature=sig,
            timestamp_epoch=ts_epoch,
            status="pending",
            attempts=0,
        )
        db.add(delivery)
        db.flush()
        _attempt_delivery(wh, delivery, env=env)
        deliveries.append(_serialize_delivery(delivery))
    return deliveries


def _attempt_delivery(
    wh: PlatformIntegrationWebhook,
    delivery: PlatformWebhookDelivery,
    *,
    env: str = "production",
    verify: bool | Any = True,
    transport: httpx.BaseTransport | None = None,
) -> None:
    delivery.attempts += 1
    try:
        _enforce_delivery_policy(env=env, transport=transport, verify=verify)
        target_url = wh.url
        headers = {
            "X-Rooman-Event-Id": delivery.event_id,
            "X-Rooman-Event-Type": delivery.event_type,
            "X-Rooman-Signature": f"t={delivery.timestamp_epoch},v1={delivery.signature}",
        }
        extensions: dict[str, Any] = {}
        if transport is None:
            target_url, host_header, sni_hostname = resolve_and_pin_webhook_target(wh.url, env=env)
            headers["Host"] = host_header
            extensions["sni_hostname"] = sni_hostname
        else:
            _validate_webhook_url(wh.url, env=env)
        with httpx.Client(
            timeout=5.0,
            follow_redirects=False,
            trust_env=False,
            verify=verify,
            transport=transport,
        ) as client:
            resp = client.post(
                target_url,
                json=delivery.payload,
                headers=headers,
                extensions=extensions,
            )
        delivery.last_status_code = resp.status_code
        if 200 <= resp.status_code < 300:
            delivery.status = "delivered"
            delivery.delivered_at = now_utc()
            delivery.last_error = None
        else:
            delivery.status = "retrying"
            delivery.last_error = f"HTTP {resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        delivery.status = "retrying"
        delivery.last_error = str(exc)[:450]


def _serialize_delivery(d: PlatformWebhookDelivery) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "webhook_id": str(d.webhook_id),
        "event_id": d.event_id,
        "event_type": d.event_type,
        "status": d.status,
        "attempts": d.attempts,
        "last_status_code": d.last_status_code,
        "last_error": d.last_error,
        "delivered_at": d.delivered_at.isoformat() if d.delivered_at else None,
        "created_at": d.created_at.isoformat(),
    }


def list_webhook_deliveries(
    ctx: PlatformContext, p: Principal, webhook_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        wh = db.get(PlatformIntegrationWebhook, webhook_id)
        if wh is None:
            raise NotFound("webhook not found")
        rows = db.scalars(
            select(PlatformWebhookDelivery)
            .where(PlatformWebhookDelivery.webhook_id == webhook_id)
            .order_by(PlatformWebhookDelivery.created_at.desc())
        ).all()
        return [_serialize_delivery(d) for d in rows]


def retry_webhook_delivery(
    ctx: PlatformContext, p: Principal, delivery_id: uuid.UUID
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        delivery = db.get(PlatformWebhookDelivery, delivery_id)
        if delivery is None:
            raise NotFound("delivery not found")
        wh = db.get(PlatformIntegrationWebhook, delivery.webhook_id)
        if wh is None:
            raise NotFound("webhook not found")
        _attempt_delivery(wh, delivery, env=ctx.settings.env)
        db.flush()
        return _serialize_delivery(delivery)
