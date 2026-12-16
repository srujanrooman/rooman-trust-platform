"""Billing service — subscription plans, customer subscriptions, invoices, usage."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.billing.models import (
    BillingInvoice,
    BillingUsageRecord,
    CustomerSubscription,
    SubscriptionPlan,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, NotFound, ValidationFailed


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
        resource_kind="billing",
        resource_id=resource_id,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=metadata or {},
    )


def _require_permission(p: Principal, perm: str) -> None:
    authorize(p, perm)


# --- Plan views ---


def _plan_view(p: SubscriptionPlan) -> dict[str, Any]:
    return p.to_dict()


def _subscription_view(s: CustomerSubscription) -> dict[str, Any]:
    return s.to_dict()


def _invoice_view(i: BillingInvoice) -> dict[str, Any]:
    return i.to_dict()


def _usage_view(u: BillingUsageRecord) -> dict[str, Any]:
    return u.to_dict()


# --- Plan CRUD ---


def create_plan(
    ctx: PlatformContext,
    p: Principal,
    *,
    plan_key: str,
    name: str,
    description: str | None = None,
    price_cents: int = 0,
    currency: str = "USD",
    billing_cycle: str = "monthly",
    features: list[str] | None = None,
    is_public: bool = True,
) -> dict[str, Any]:
    """Create a subscription plan. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    clean_key = plan_key.strip().lower()
    if not clean_key:
        raise ValidationFailed("plan_key is required")
    if len(clean_key) > 80:
        raise ValidationFailed("plan_key must be at most 80 characters")
    if not name or not name.strip():
        raise ValidationFailed("plan name is required")
    if price_cents < 0:
        raise ValidationFailed("price_cents must be non-negative")
    if billing_cycle not in ("monthly", "yearly", "weekly", "daily"):
        raise ValidationFailed("billing_cycle must be monthly, yearly, weekly, or daily")
    if currency not in ("USD", "EUR", "GBP", "INR"):
        raise ValidationFailed("unsupported currency")

    now = _now()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        existing = s.scalar(
            select(SubscriptionPlan).where(
                SubscriptionPlan.tenant_id == p.tenant_id,
                SubscriptionPlan.plan_key == clean_key,
            )
        )
        if existing:
            raise Conflict(f"plan '{clean_key}' already exists")
        plan = SubscriptionPlan(
            tenant_id=p.tenant_id,
            plan_key=clean_key,
            name=name.strip(),
            description=description,
            price_cents=price_cents,
            currency=currency,
            billing_cycle=billing_cycle,
            features_json=features or [],
            is_active=True,
            is_public=is_public,
            created_at=now,
            updated_at=now,
        )
        s.add(plan)
        s.flush()
        plan_id = plan.id
        _audit(
            s,
            p,
            "billing.plan.created",
            plan_id,
            {"plan_key": clean_key, "name": name.strip(), "price_cents": price_cents},
        )
        return _plan_view(plan)


def list_plans(
    ctx: PlatformContext, p: Principal, include_inactive: bool = False
) -> list[dict[str, Any]]:
    """List plans for the tenant. Requires tenant.admin or plan public visibility."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(SubscriptionPlan).where(SubscriptionPlan.tenant_id == p.tenant_id)
        if not include_inactive:
            stmt = stmt.where(SubscriptionPlan.is_active.is_(True))
        stmt = stmt.order_by(SubscriptionPlan.created_at.desc())
        rows = s.scalars(stmt).all()
        return [_plan_view(r) for r in rows]


def get_plan(ctx: PlatformContext, p: Principal, plan_id: uuid.UUID) -> dict[str, Any]:
    """Get a single plan."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = s.get(SubscriptionPlan, plan_id)
        if plan is None or plan.tenant_id != p.tenant_id:
            raise NotFound("plan not found")
        return _plan_view(plan)


def update_plan(
    ctx: PlatformContext,
    p: Principal,
    plan_id: uuid.UUID,
    *,
    name: str | None = None,
    description: str | None = None,
    price_cents: int | None = None,
    currency: str | None = None,
    billing_cycle: str | None = None,
    features: list[str] | None = None,
    is_active: bool | None = None,
    is_public: bool | None = None,
) -> dict[str, Any]:
    """Update a plan. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = s.get(SubscriptionPlan, plan_id)
        if plan is None or plan.tenant_id != p.tenant_id:
            raise NotFound("plan not found")
        if name is not None:
            if not name.strip():
                raise ValidationFailed("plan name is required")
            plan.name = name.strip()
        if description is not None:
            plan.description = description
        if price_cents is not None:
            if price_cents < 0:
                raise ValidationFailed("price_cents must be non-negative")
            plan.price_cents = price_cents
        if currency is not None:
            if currency not in ("USD", "EUR", "GBP", "INR"):
                raise ValidationFailed("unsupported currency")
            plan.currency = currency
        if billing_cycle is not None:
            if billing_cycle not in ("monthly", "yearly", "weekly", "daily"):
                raise ValidationFailed("billing_cycle must be monthly, yearly, weekly, or daily")
            plan.billing_cycle = billing_cycle
        if features is not None:
            plan.features_json = features
        if is_active is not None:
            plan.is_active = is_active
        if is_public is not None:
            plan.is_public = is_public
        plan.updated_at = _now()
        _audit(
            s,
            p,
            "billing.plan.updated",
            plan.id,
            {"plan_key": plan.plan_key},
        )
        return _plan_view(plan)


def delete_plan(ctx: PlatformContext, p: Principal, plan_id: uuid.UUID) -> dict[str, Any]:
    """Delete a plan. Requires tenant.admin. Rejected if subscriptions exist."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = s.get(SubscriptionPlan, plan_id)
        if plan is None or plan.tenant_id != p.tenant_id:
            raise NotFound("plan not found")
        subs = s.scalars(
            select(CustomerSubscription).where(
                CustomerSubscription.plan_id == plan.id,
                CustomerSubscription.status == "active",
            )
        ).all()
        if subs:
            raise Conflict("cannot delete plan with active subscriptions")
        s.delete(plan)
        _audit(s, p, "billing.plan.deleted", plan.id, {"plan_key": plan.plan_key})
        return {"deleted": True}


# --- Subscription CRUD ---


def create_subscription(
    ctx: PlatformContext,
    p: Principal,
    *,
    customer_id: uuid.UUID,
    plan_id: uuid.UUID,
    trial_days: int = 0,
) -> dict[str, Any]:
    """Create a customer subscription. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        plan = s.get(SubscriptionPlan, plan_id)
        if plan is None or plan.tenant_id != p.tenant_id:
            raise NotFound("plan not found")
        if not plan.is_active:
            raise Conflict("cannot subscribe to an inactive plan")
        existing = s.scalars(
            select(CustomerSubscription).where(
                CustomerSubscription.tenant_id == p.tenant_id,
                CustomerSubscription.customer_id == customer_id,
                CustomerSubscription.status == "active",
            )
        ).all()
        if existing:
            raise Conflict("customer already has an active subscription")
        now = _now()
        period_start = now
        period_end = (
            now + timedelta(days=30)
            if plan.billing_cycle == "monthly"
            else now + timedelta(days=365)
        )
        trial_end = now + timedelta(days=trial_days) if trial_days > 0 else None
        sub = CustomerSubscription(
            tenant_id=p.tenant_id,
            customer_id=customer_id,
            plan_id=plan_id,
            status="trialing" if trial_end else "active",
            current_period_start=period_start,
            current_period_end=period_end,
            trial_start=now if trial_end else None,
            trial_end=trial_end,
            created_at=now,
            updated_at=now,
        )
        s.add(sub)
        s.flush()
        sub_id = sub.id
        _audit(
            s,
            p,
            "billing.subscription.created",
            sub_id,
            {"customer_id": str(customer_id), "plan_id": str(plan_id), "status": sub.status},
        )
        return _subscription_view(sub)


def list_subscriptions(
    ctx: PlatformContext,
    p: Principal,
    *,
    customer_id: uuid.UUID | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    """List subscriptions for the tenant. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(CustomerSubscription).where(CustomerSubscription.tenant_id == p.tenant_id)
        if customer_id is not None:
            stmt = stmt.where(CustomerSubscription.customer_id == customer_id)
        if status:
            stmt = stmt.where(CustomerSubscription.status == status)
        stmt = stmt.order_by(CustomerSubscription.created_at.desc())
        rows = s.scalars(stmt).all()
        return [_subscription_view(r) for r in rows]


def get_subscription(
    ctx: PlatformContext, p: Principal, subscription_id: uuid.UUID
) -> dict[str, Any]:
    """Get a single subscription."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(CustomerSubscription, subscription_id)
        if sub is None or sub.tenant_id != p.tenant_id:
            raise NotFound("subscription not found")
        return _subscription_view(sub)


def cancel_subscription(
    ctx: PlatformContext,
    p: Principal,
    subscription_id: uuid.UUID,
    *,
    at_period_end: bool = True,
) -> dict[str, Any]:
    """Cancel a subscription. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(CustomerSubscription, subscription_id)
        if sub is None or sub.tenant_id != p.tenant_id:
            raise NotFound("subscription not found")
        if sub.status in ("canceled", "expired"):
            raise Conflict(f"subscription is already {sub.status}")
        if at_period_end:
            sub.cancel_at_period_end = True
            sub.status = "active"
        else:
            sub.status = "canceled"
            sub.canceled_at = _now()
        sub.updated_at = _now()
        _audit(
            s,
            p,
            "billing.subscription.canceled",
            sub.id,
            {"at_period_end": at_period_end, "status": sub.status},
        )
        return _subscription_view(sub)


# --- Invoices ---


def create_invoice(
    ctx: PlatformContext,
    p: Principal,
    *,
    subscription_id: uuid.UUID,
    amount_cents: int,
    currency: str = "USD",
    due_in_days: int = 30,
    lines: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create an invoice for a subscription. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    if amount_cents < 0:
        raise ValidationFailed("amount_cents must be non-negative")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(CustomerSubscription, subscription_id)
        if sub is None or sub.tenant_id != p.tenant_id:
            raise NotFound("subscription not found")
        now = _now()
        invoice_number = f"INV-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8]}"
        inv = BillingInvoice(
            tenant_id=p.tenant_id,
            subscription_id=subscription_id,
            invoice_number=invoice_number,
            amount_cents=amount_cents,
            currency=currency,
            status="draft",
            issued_at=now,
            due_at=now + timedelta(days=due_in_days),
            lines_json=lines or [],
            created_at=now,
            updated_at=now,
        )
        s.add(inv)
        s.flush()
        inv_id = inv.id
        _audit(
            s,
            p,
            "billing.invoice.created",
            inv_id,
            {"invoice_number": invoice_number, "amount_cents": amount_cents},
        )
        return _invoice_view(inv)


def list_invoices(
    ctx: PlatformContext,
    p: Principal,
    *,
    subscription_id: uuid.UUID | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List invoices for the tenant. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(BillingInvoice).where(BillingInvoice.tenant_id == p.tenant_id)
        if subscription_id is not None:
            stmt = stmt.where(BillingInvoice.subscription_id == subscription_id)
        if status:
            stmt = stmt.where(BillingInvoice.status == status)
        stmt = stmt.order_by(BillingInvoice.created_at.desc()).offset(offset).limit(min(limit, 200))
        rows = s.scalars(stmt).all()
        return {
            "items": [_invoice_view(r) for r in rows],
            "limit": min(limit, 200),
            "offset": offset,
        }


def mark_invoice_paid(
    ctx: PlatformContext,
    p: Principal,
    invoice_id: uuid.UUID,
) -> dict[str, Any]:
    """Mark an invoice as paid. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        inv = s.get(BillingInvoice, invoice_id)
        if inv is None or inv.tenant_id != p.tenant_id:
            raise NotFound("invoice not found")
        if inv.status == "paid":
            raise Conflict("invoice is already paid")
        inv.status = "paid"
        inv.paid_at = _now()
        inv.updated_at = inv.paid_at
        _audit(
            s,
            p,
            "billing.invoice.paid",
            inv.id,
            {"invoice_number": inv.invoice_number},
        )
        return _invoice_view(inv)


# --- Usage ---


def record_usage(
    ctx: PlatformContext,
    p: Principal,
    *,
    subscription_id: uuid.UUID,
    metric: str,
    quantity: int = 1,
    recorded_at: datetime | None = None,
    period_start: datetime | None = None,
    period_end: datetime | None = None,
) -> dict[str, Any]:
    """Record metered usage for a subscription. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    if quantity < 0:
        raise ValidationFailed("quantity must be non-negative")
    if not metric or not metric.strip():
        raise ValidationFailed("metric is required")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(CustomerSubscription, subscription_id)
        if sub is None or sub.tenant_id != p.tenant_id:
            raise NotFound("subscription not found")
        now = _now()
        usage = BillingUsageRecord(
            tenant_id=p.tenant_id,
            subscription_id=subscription_id,
            metric=metric.strip(),
            quantity=quantity,
            recorded_at=recorded_at or now,
            period_start=period_start,
            period_end=period_end,
            created_at=now,
        )
        s.add(usage)
        s.flush()
        usage_id = usage.id
        _audit(
            s,
            p,
            "billing.usage.recorded",
            usage_id,
            {
                "subscription_id": str(subscription_id),
                "metric": metric.strip(),
                "quantity": quantity,
            },
        )
        return _usage_view(usage)


def list_usage(
    ctx: PlatformContext,
    p: Principal,
    *,
    subscription_id: uuid.UUID | None = None,
    metric: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List usage records for the tenant. Requires tenant.admin."""
    _require_permission(p, "tenant.admin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(BillingUsageRecord).where(BillingUsageRecord.tenant_id == p.tenant_id)
        if subscription_id is not None:
            stmt = stmt.where(BillingUsageRecord.subscription_id == subscription_id)
        if metric:
            stmt = stmt.where(BillingUsageRecord.metric == metric)
        stmt = (
            stmt.order_by(BillingUsageRecord.recorded_at.desc())
            .offset(offset)
            .limit(min(limit, 200))
        )
        rows = s.scalars(stmt).all()
        return {"items": [_usage_view(r) for r in rows], "limit": min(limit, 200), "offset": offset}
