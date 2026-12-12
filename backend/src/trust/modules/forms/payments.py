"""Order forms and payment-provider adapter framework for Rooman Trust Forms.

Supports a local/mock adapter for development & testing alongside optional
configured payment gateway adapters. Never fabricates live gateway credentials
or claims a real payment occurred without a verified provider response.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import select

from trust.modules.forms._common import audit_event, check_perm, now_utc, scope_form
from trust.modules.forms.models import FormPaymentEvent, FormPaymentOrder, FormSubmission
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, NotFound, Unauthenticated, ValidationFailed

SUPPORTED_CURRENCIES = frozenset({"INR", "USD", "EUR", "GBP"})
ORDER_STATUSES = frozenset(
    {"created", "pending", "authorized", "paid", "failed", "refunded", "cancelled"}
)


@dataclass(frozen=True)
class CheckoutResult:
    provider_order_id: str
    status: str
    simulated: bool
    checkout_url: str | None
    raw: dict[str, Any]


class PaymentProvider(Protocol):
    name: str
    simulated: bool

    def validate_configured(self) -> None:
        ...

    def create_checkout(self, order: FormPaymentOrder, *, outcome: str = "paid") -> CheckoutResult:
        ...

    def verify_webhook(self, raw_body: bytes, signature: str | None) -> bool:
        ...

    def reconcile(self, order: FormPaymentOrder) -> str:
        ...


class MockLocalPaymentAdapter:
    """Development/test-only local payment adapter (never a live payment gateway)."""

    name = "mock_local"
    simulated = True

    def __init__(self, webhook_secret: str | None = None) -> None:
        self._secret = webhook_secret or os.environ.get(
            "TRUST_MOCK_PAYMENT_WEBHOOK_SECRET", "rooman-mock-payment-dev-secret"
        )

    def validate_configured(self) -> None:
        return None

    def create_checkout(self, order: FormPaymentOrder, *, outcome: str = "paid") -> CheckoutResult:
        if outcome not in {"paid", "failed", "pending", "authorized"}:
            raise ValidationFailed("invalid mock checkout outcome")
        pid = order.provider_order_id or f"mock_ord_{order.id.hex[:16]}"
        return CheckoutResult(
            provider_order_id=pid,
            status=outcome,
            simulated=True,
            checkout_url=None,
            raw={"adapter": "mock_local", "simulated": True, "outcome": outcome},
        )

    def verify_webhook(self, raw_body: bytes, signature: str | None) -> bool:
        if not signature:
            return False
        expected = hmac.new(
            self._secret.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        sig = signature.removeprefix("sha256=")
        return hmac.compare_digest(expected, sig)

    def reconcile(self, order: FormPaymentOrder) -> str:
        return order.status


class ConfiguredGatewayAdapter:
    """Optional external gateway adapter requiring explicit environment credentials."""

    simulated = False

    def __init__(self, provider: str) -> None:
        self.name = provider
        prefix = f"TRUST_PAYMENT_{provider.upper()}"
        self._api_key = os.environ.get(f"{prefix}_API_KEY", "").strip()
        self._webhook_secret = os.environ.get(f"{prefix}_WEBHOOK_SECRET", "").strip()

    def validate_configured(self) -> None:
        self._require_configured()

    def _require_configured(self) -> None:
        if not self._api_key or not self._webhook_secret:
            raise ValidationFailed(
                f"payment provider '{self.name}' is not configured; "
                "set provider API key and webhook secret or use 'mock_local' for dev/testing"
            )

    def create_checkout(self, order: FormPaymentOrder, *, outcome: str = "paid") -> CheckoutResult:
        self._require_configured()
        raise ValidationFailed(
            f"live checkout for '{self.name}' requires an external provider session; "
            "awaiting webhook confirmation"
        )

    def verify_webhook(self, raw_body: bytes, signature: str | None) -> bool:
        self._require_configured()
        if not signature:
            return False
        expected = hmac.new(
            self._webhook_secret.encode("utf-8"), raw_body, hashlib.sha256
        ).hexdigest()
        sig = signature.removeprefix("sha256=")
        return hmac.compare_digest(expected, sig)

    def reconcile(self, order: FormPaymentOrder) -> str:
        self._require_configured()
        return order.status


def get_payment_provider(provider: str) -> PaymentProvider:
    if provider == "mock_local":
        return MockLocalPaymentAdapter()
    if provider in {"stripe", "razorpay"}:
        return ConfiguredGatewayAdapter(provider)
    raise ValidationFailed(f"unsupported payment provider '{provider}'")


def _serialize_order(order: FormPaymentOrder, events: list[FormPaymentEvent] | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(order.id),
        "tenant_id": str(order.tenant_id),
        "form_id": str(order.form_id),
        "submission_id": str(order.submission_id) if order.submission_id else None,
        "order_number": order.order_number,
        "provider": order.provider,
        "simulated": order.provider == "mock_local",
        "provider_order_id": order.provider_order_id,
        "idempotency_key": order.idempotency_key,
        "currency": order.currency,
        "amount_minor": order.amount_minor,
        "line_items": order.line_items,
        "status": order.status,
        "receipt_number": order.receipt_number,
        "receipt_data": order.receipt_data,
        "paid_at": order.paid_at.isoformat() if order.paid_at else None,
        "created_at": order.created_at.isoformat(),
        "updated_at": order.updated_at.isoformat(),
    }
    if events is not None:
        out["events"] = [
            {
                "id": str(e.id),
                "event_type": e.event_type,
                "provider_event_id": e.provider_event_id,
                "verified": e.verified,
                "payload": e.payload,
                "created_at": e.created_at.isoformat(),
            }
            for e in events
        ]
    return out


def _compute_line_items(
    items: list[dict[str, Any]], catalog: dict[str, Any] | None = None
) -> tuple[int, list[dict[str, Any]]]:
    if not items:
        raise ValidationFailed("at least one line item is required")
    total = 0
    normalized: list[dict[str, Any]] = []
    for raw in items:
        sku = str(raw.get("sku", "")).strip() or "item"
        qty = int(raw.get("quantity", 1))
        if qty < 1 or qty > 10_000:
            raise ValidationFailed("line item quantity must be between 1 and 10000")
        if catalog:
            if sku not in catalog:
                raise ValidationFailed(f"unknown catalog sku '{sku}'")
            cat_item = catalog[sku]
            name = str(cat_item.get("name") or sku)
            unit_minor = int(cat_item["unit_amount_minor"])
        else:
            name = str(raw.get("name", "")).strip() or sku
            unit_minor = int(raw.get("unit_amount_minor", 0))
        if unit_minor < 0:
            raise ValidationFailed("line item unit_amount_minor cannot be negative")
        line_total = qty * unit_minor
        total += line_total
        normalized.append(
            {
                "sku": sku[:64],
                "name": name[:160],
                "quantity": qty,
                "unit_amount_minor": unit_minor,
                "line_total_minor": line_total,
            }
        )
    return total, normalized


def _issue_receipt(order: FormPaymentOrder, simulated: bool) -> None:
    if not order.receipt_number:
        order.receipt_number = f"RCPT-{order.order_number}"
    order.receipt_data = {
        "receipt_number": order.receipt_number,
        "order_number": order.order_number,
        "provider": order.provider,
        "simulated": simulated,
        "currency": order.currency,
        "amount_minor": order.amount_minor,
        "line_items": order.line_items,
        "issued_at": (order.paid_at or now_utc()).isoformat(),
    }


def create_order(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    line_items: list[dict[str, Any]],
    currency: str = "INR",
    provider: str = "mock_local",
    idempotency_key: str | None = None,
    submission_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.submit")
    cur = currency.upper().strip()
    if cur not in SUPPORTED_CURRENCIES:
        raise ValidationFailed(f"unsupported currency '{currency}'")
    if provider == "mock_local" and ctx.settings.env == "production":
        raise ValidationFailed("mock_local payment adapter is disabled in production")
    adapter = get_payment_provider(provider)
    adapter.validate_configured()
    idem = (idempotency_key or "").strip() or f"idem_{secrets.token_hex(12)}"

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        form = scope_form(db, p, form_id)
        catalog = ((form.settings or {}).get("payment") or {}).get("catalog")
        amount_minor, normalized = _compute_line_items(
            line_items, catalog=catalog if isinstance(catalog, dict) else None
        )
        existing = db.scalar(
            select(FormPaymentOrder).where(
                FormPaymentOrder.tenant_id == p.tenant_id,
                FormPaymentOrder.idempotency_key == idem,
            )
        )
        if existing is not None:
            return _serialize_order(existing)

        if submission_id is not None:
            sub = db.get(FormSubmission, submission_id)
            if sub is None or sub.form_id != form_id:
                raise NotFound("submission not found for form")

        order_num = f"ORD-{now_utc().strftime('%Y%m%d')}-{secrets.token_hex(3).upper()}"
        order = FormPaymentOrder(
            tenant_id=p.tenant_id,
            form_id=form_id,
            submission_id=submission_id,
            order_number=order_num,
            provider=provider,
            idempotency_key=idem,
            currency=cur,
            amount_minor=amount_minor,
            line_items=normalized,
            status="created",
            created_by=p.user_id,
        )
        db.add(order)
        db.flush()
        db.add(
            FormPaymentEvent(
                tenant_id=p.tenant_id,
                order_id=order.id,
                event_type="order.created",
                payload={"amount_minor": amount_minor, "currency": cur, "provider": provider},
                verified=True,
            )
        )
        audit_event(
            db,
            p,
            "form.order.created",
            "form_payment_order",
            order.id,
            {"order_number": order_num, "amount_minor": amount_minor, "provider": provider},
        )
        db.flush()
        return _serialize_order(order)


def list_orders(
    ctx: PlatformContext, p: Principal, form_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        scope_form(db, p, form_id)
        rows = db.scalars(
            select(FormPaymentOrder)
            .where(FormPaymentOrder.form_id == form_id)
            .order_by(FormPaymentOrder.created_at.desc())
        ).all()
        return [_serialize_order(r) for r in rows]


def get_order(
    ctx: PlatformContext, p: Principal, order_id: uuid.UUID
) -> dict[str, Any]:
    check_perm(ctx, p, "form.submit")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        order = db.get(FormPaymentOrder, order_id)
        if order is None:
            raise NotFound("order not found")
        events = db.scalars(
            select(FormPaymentEvent)
            .where(FormPaymentEvent.order_id == order_id)
            .order_by(FormPaymentEvent.created_at.asc())
        ).all()
        return _serialize_order(order, list(events))


def checkout_order(
    ctx: PlatformContext,
    p: Principal,
    order_id: uuid.UUID,
    *,
    outcome: str = "paid",
) -> dict[str, Any]:
    check_perm(ctx, p, "form.submit")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        order = db.get(FormPaymentOrder, order_id)
        if order is None:
            raise NotFound("order not found")
        if order.status == "paid":
            return _serialize_order(order)
        if order.status in {"cancelled", "refunded"}:
            raise Conflict(f"cannot checkout order in status '{order.status}'")

        adapter = get_payment_provider(order.provider)
        result = adapter.create_checkout(order, outcome=outcome)
        order.provider_order_id = result.provider_order_id
        order.status = result.status
        order.updated_at = now_utc()
        if result.status == "paid":
            order.paid_at = now_utc()
            _issue_receipt(order, adapter.simulated)

        db.add(
            FormPaymentEvent(
                tenant_id=p.tenant_id,
                order_id=order.id,
                event_type=f"checkout.{result.status}",
                payload=result.raw,
                verified=True,
            )
        )
        audit_event(
            db,
            p,
            f"form.order.{result.status}",
            "form_payment_order",
            order.id,
            {"provider": order.provider, "simulated": adapter.simulated},
        )
        db.flush()
        return _serialize_order(order)


def handle_payment_webhook(
    ctx: PlatformContext,
    provider: str,
    raw_body: bytes,
    signature: str | None,
) -> dict[str, Any]:
    adapter = get_payment_provider(provider)
    if not adapter.verify_webhook(raw_body, signature):
        raise Unauthenticated("invalid payment webhook signature")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except ValueError as exc:
        raise ValidationFailed("invalid payment webhook JSON") from exc

    tenant_id_raw = payload.get("tenant_id")
    order_id_raw = payload.get("order_id")
    event_id = str(payload.get("provider_event_id") or "").strip()
    new_status = str(payload.get("status") or "").strip()
    if not tenant_id_raw or not order_id_raw or not event_id or new_status not in ORDER_STATUSES:
        raise ValidationFailed("webhook requires tenant_id, order_id, provider_event_id, and valid status")

    tenant_id = uuid.UUID(str(tenant_id_raw))
    order_id = uuid.UUID(str(order_id_raw))

    with tenant_session(tenant_id, ctx.engine, None) as db:
        dup = db.scalar(
            select(FormPaymentEvent).where(
                FormPaymentEvent.tenant_id == tenant_id,
                FormPaymentEvent.provider_event_id == event_id,
            )
        )
        order = db.get(FormPaymentOrder, order_id)
        if order is None:
            raise NotFound("order not found")
        if dup is not None:
            return {"duplicate": True, "order": _serialize_order(order)}
        if "amount_minor" in payload and int(payload["amount_minor"]) != order.amount_minor:
            raise ValidationFailed("webhook amount_minor does not match order amount")
        if "currency" in payload and str(payload["currency"]).upper() != order.currency:
            raise ValidationFailed("webhook currency does not match order currency")

        order.status = new_status
        order.updated_at = now_utc()
        if new_status == "paid":
            order.paid_at = order.paid_at or now_utc()
            _issue_receipt(order, adapter.simulated)

        db.add(
            FormPaymentEvent(
                tenant_id=tenant_id,
                order_id=order.id,
                event_type=f"webhook.{new_status}",
                provider_event_id=event_id,
                payload=payload,
                verified=True,
            )
        )
        db.flush()
        return {"duplicate": False, "order": _serialize_order(order)}


def reconcile_order(
    ctx: PlatformContext, p: Principal, order_id: uuid.UUID
) -> dict[str, Any]:
    check_perm(ctx, p, "form.review")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        order = db.get(FormPaymentOrder, order_id)
        if order is None:
            raise NotFound("order not found")
        adapter = get_payment_provider(order.provider)
        reconciled_status = adapter.reconcile(order)
        order.status = reconciled_status
        order.updated_at = now_utc()
        db.add(
            FormPaymentEvent(
                tenant_id=p.tenant_id,
                order_id=order.id,
                event_type="order.reconciled",
                payload={"status": reconciled_status, "simulated": adapter.simulated},
                verified=True,
            )
        )
        audit_event(
            db,
            p,
            "form.order.reconciled",
            "form_payment_order",
            order.id,
            {"status": reconciled_status, "simulated": adapter.simulated},
        )
        db.flush()
        return _serialize_order(order)
