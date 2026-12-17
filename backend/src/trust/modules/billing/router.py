"""Billing and subscription HTTP API."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from trust.modules.billing import service
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.auth import get_ctx, get_principal

router = APIRouter(prefix="/api/v1/billing", tags=["billing"])


def _ctx(request: Request) -> PlatformContext:
    return get_ctx(request)


# --- Plan schemas ---


class PlanCreateIn(BaseModel):
    plan_key: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    price_cents: int = Field(default=0, ge=0)
    currency: str = Field(default="USD", pattern="^(USD|EUR|GBP|INR)$")
    billing_cycle: str = Field(default="monthly", pattern="^(monthly|yearly|weekly|daily)$")
    features: list[str] = Field(default_factory=list)
    is_public: bool = Field(default=True)


class PlanUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    price_cents: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, pattern="^(USD|EUR|GBP|INR)$")
    billing_cycle: str | None = Field(default=None, pattern="^(monthly|yearly|weekly|daily)$")
    features: list[str] | None = None
    is_active: bool | None = None
    is_public: bool | None = None


class PlanOut(BaseModel):
    id: str
    tenant_id: str
    plan_key: str
    name: str
    description: str | None
    price_cents: int
    currency: str
    billing_cycle: str
    features: list[str]
    is_active: bool
    is_public: bool
    created_at: str
    updated_at: str


# --- Subscription schemas ---


class SubscriptionCreateIn(BaseModel):
    customer_id: uuid.UUID
    plan_id: uuid.UUID
    trial_days: int = Field(default=0, ge=0, le=365)


class SubscriptionOut(BaseModel):
    id: str
    tenant_id: str
    customer_id: str
    plan_id: str
    status: str
    current_period_start: str | None
    current_period_end: str | None
    cancel_at_period_end: bool
    canceled_at: str | None
    trial_start: str | None
    trial_end: str | None
    metadata: dict[str, Any]
    created_at: str
    updated_at: str


class SubscriptionCancelIn(BaseModel):
    at_period_end: bool = Field(default=True)


# --- Invoice schemas ---


class InvoiceCreateIn(BaseModel):
    subscription_id: uuid.UUID
    amount_cents: int = Field(ge=0)
    currency: str = Field(default="USD", pattern="^(USD|EUR|GBP|INR)$")
    due_in_days: int = Field(default=30, ge=0, le=365)
    lines: list[dict[str, Any]] = Field(default_factory=list)


class InvoiceOut(BaseModel):
    id: str
    tenant_id: str
    subscription_id: str
    invoice_number: str
    amount_cents: int
    currency: str
    status: str
    issued_at: str | None
    due_at: str | None
    paid_at: str | None
    lines: list[dict[str, Any]]
    created_at: str
    updated_at: str


# --- Usage schemas ---


class UsageCreateIn(BaseModel):
    subscription_id: uuid.UUID
    metric: str = Field(min_length=1, max_length=80)
    quantity: int = Field(default=1, ge=0)
    recorded_at: datetime | None = None
    period_start: datetime | None = None
    period_end: datetime | None = None


class UsageOut(BaseModel):
    id: str
    tenant_id: str
    subscription_id: str
    metric: str
    quantity: int
    recorded_at: str
    period_start: str | None
    period_end: str | None
    created_at: str


# --- Plan routes ---


@router.post("/plans", status_code=201)
def create_plan(
    body: PlanCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> PlanOut:
    result = service.create_plan(
        _ctx(request),
        p,
        plan_key=body.plan_key,
        name=body.name,
        description=body.description,
        price_cents=body.price_cents,
        currency=body.currency,
        billing_cycle=body.billing_cycle,
        features=body.features,
        is_public=body.is_public,
    )
    return PlanOut(**result)


@router.get("/plans")
def list_plans(
    request: Request,
    p: Principal = Depends(get_principal),
    include_inactive: bool = Query(default=False),
) -> list[PlanOut]:
    items = service.list_plans(_ctx(request), p, include_inactive=include_inactive)
    return [PlanOut(**i) for i in items]


@router.get("/plans/{plan_id}")
def get_plan(
    plan_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> PlanOut:
    result = service.get_plan(_ctx(request), p, plan_id)
    return PlanOut(**result)


@router.patch("/plans/{plan_id}")
def update_plan(
    plan_id: uuid.UUID,
    body: PlanUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> PlanOut:
    result = service.update_plan(
        _ctx(request),
        p,
        plan_id,
        name=body.name,
        description=body.description,
        price_cents=body.price_cents,
        currency=body.currency,
        billing_cycle=body.billing_cycle,
        features=body.features,
        is_active=body.is_active,
        is_public=body.is_public,
    )
    return PlanOut(**result)


@router.delete("/plans/{plan_id}")
def delete_plan(
    plan_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.delete_plan(_ctx(request), p, plan_id)


# --- Subscription routes ---


@router.post("/subscriptions", status_code=201)
def create_subscription(
    body: SubscriptionCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> SubscriptionOut:
    result = service.create_subscription(
        _ctx(request),
        p,
        customer_id=body.customer_id,
        plan_id=body.plan_id,
        trial_days=body.trial_days,
    )
    return SubscriptionOut(**result)


@router.get("/subscriptions")
def list_subscriptions(
    request: Request,
    p: Principal = Depends(get_principal),
    customer_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(
        default=None, pattern="^(active|trialing|canceled|expired|past_due)$"
    ),
) -> list[SubscriptionOut]:
    items = service.list_subscriptions(_ctx(request), p, customer_id=customer_id, status=status)
    return [SubscriptionOut(**i) for i in items]


@router.get("/subscriptions/{subscription_id}")
def get_subscription(
    subscription_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> SubscriptionOut:
    result = service.get_subscription(_ctx(request), p, subscription_id)
    return SubscriptionOut(**result)


@router.post("/subscriptions/{subscription_id}/cancel")
def cancel_subscription(
    subscription_id: uuid.UUID,
    body: SubscriptionCancelIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> SubscriptionOut:
    result = service.cancel_subscription(
        _ctx(request), p, subscription_id, at_period_end=body.at_period_end
    )
    return SubscriptionOut(**result)


# --- Invoice routes ---


@router.post("/invoices", status_code=201)
def create_invoice(
    body: InvoiceCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> InvoiceOut:
    result = service.create_invoice(
        _ctx(request),
        p,
        subscription_id=body.subscription_id,
        amount_cents=body.amount_cents,
        currency=body.currency,
        due_in_days=body.due_in_days,
        lines=body.lines,
    )
    return InvoiceOut(**result)


@router.get("/invoices")
def list_invoices(
    request: Request,
    p: Principal = Depends(get_principal),
    subscription_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, pattern="^(draft|open|paid|unpaid|void)$"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    result = service.list_invoices(
        _ctx(request), p, subscription_id=subscription_id, status=status, limit=limit, offset=offset
    )
    return {
        "items": [InvoiceOut(**i) for i in result["items"]],
        "limit": result["limit"],
        "offset": result["offset"],
    }


@router.post("/invoices/{invoice_id}/pay")
def mark_invoice_paid(
    invoice_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> InvoiceOut:
    result = service.mark_invoice_paid(_ctx(request), p, invoice_id)
    return InvoiceOut(**result)


# --- Usage routes ---


@router.post("/usage", status_code=201)
def record_usage(
    body: UsageCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> UsageOut:
    result = service.record_usage(
        _ctx(request),
        p,
        subscription_id=body.subscription_id,
        metric=body.metric,
        quantity=body.quantity,
        recorded_at=body.recorded_at,
        period_start=body.period_start,
        period_end=body.period_end,
    )
    return UsageOut(**result)


@router.get("/usage")
def list_usage(
    request: Request,
    p: Principal = Depends(get_principal),
    subscription_id: uuid.UUID | None = Query(default=None),
    metric: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    result = service.list_usage(
        _ctx(request), p, subscription_id=subscription_id, metric=metric, limit=limit, offset=offset
    )
    return {
        "items": [UsageOut(**i) for i in result["items"]],
        "limit": result["limit"],
        "offset": result["offset"],
    }
