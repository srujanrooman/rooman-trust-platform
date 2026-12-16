"""Unit tests for the Billing service."""

from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.modules.billing import service
from trust.modules.billing.models import (
    BillingInvoice,
    BillingUsageRecord,
    CustomerSubscription,
    SubscriptionPlan,
)
from trust.platform.authorization.policy import Principal
from trust.shared.errors import Conflict, NotFound, ValidationFailed


class FakeScalars:
    def __init__(self, items: list[Any]) -> None:
        self._items = list(items)

    def first(self) -> Any:
        return self._items[0] if self._items else None

    def all(self) -> list[Any]:
        return list(self._items)


class FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> FakeScalars:
        return FakeScalars(self._items)

    def scalar(self) -> Any:
        return self._items[0] if self._items else None


class FakeSession:
    def __init__(self) -> None:
        self._plans: list[SubscriptionPlan] = []
        self._subscriptions: list[CustomerSubscription] = []
        self._invoices: list[BillingInvoice] = []
        self._usage: list[BillingUsageRecord] = []
        self.committed = False

    def add(self, obj: Any) -> None:
        if isinstance(obj, SubscriptionPlan):
            if obj.id is None:
                import uuid as _uuid

                obj.id = _uuid.uuid4()
            self._plans.append(obj)
        elif isinstance(obj, CustomerSubscription):
            if obj.id is None:
                import uuid as _uuid

                obj.id = _uuid.uuid4()
            self._subscriptions.append(obj)
        elif isinstance(obj, BillingInvoice):
            if obj.id is None:
                import uuid as _uuid

                obj.id = _uuid.uuid4()
            self._invoices.append(obj)
        elif isinstance(obj, BillingUsageRecord):
            if obj.id is None:
                import uuid as _uuid

                obj.id = _uuid.uuid4()
            self._usage.append(obj)

    def flush(self) -> None:
        self.committed = True

    def get(self, klass: Any, id: Any) -> Any:
        if klass is SubscriptionPlan:
            for p in self._plans:
                if p.id == id:
                    return p
        elif klass is CustomerSubscription:
            for s in self._subscriptions:
                if s.id == id:
                    return s
        elif klass is BillingInvoice:
            for i in self._invoices:
                if i.id == id:
                    return i
        elif klass is BillingUsageRecord:
            for u in self._usage:
                if u.id == id:
                    return u
        return None

    def execute(self, stmt: Any) -> FakeResult:
        return FakeResult(self._match(stmt))

    def scalar(self, stmt: Any) -> Any:
        items = self._match(stmt)
        return items[0] if items else None

    def scalars(self, stmt: Any) -> FakeScalars:
        return FakeScalars(self._match(stmt))

    def delete(self, obj: Any) -> None:
        if isinstance(obj, SubscriptionPlan):
            self._plans = [p for p in self._plans if p.id != obj.id]
        elif isinstance(obj, CustomerSubscription):
            self._subscriptions = [s for s in self._subscriptions if s.id != obj.id]
        elif isinstance(obj, BillingInvoice):
            self._invoices = [i for i in self._invoices if i.id != obj.id]
        elif isinstance(obj, BillingUsageRecord):
            self._usage = [u for u in self._usage if u.id != obj.id]

    def _match(self, stmt: Any) -> list[Any]:

        stmt_str = str(stmt)
        if "billing_plan" in stmt_str:
            candidates = self._plans
        elif "customer_subscription" in stmt_str:
            candidates = self._subscriptions
        elif "billing_invoice" in stmt_str:
            candidates = self._invoices
        elif "billing_usage_record" in stmt_str:
            candidates = self._usage
        else:
            return []

        where_str = str(getattr(stmt, "_whereclause", ""))
        results: list[Any] = []
        for item in candidates:
            if self._matches(item, where_str):
                results.append(item)
        return results

    def _matches(self, item: Any, where_str: str) -> bool:
        import re

        # Handle metric == "xxx"
        if "metric" in where_str:
            match = re.search(r'metric.*?(["\'])(.+?)\1', where_str)
            if match:
                target_metric = match.group(2)
                if getattr(item, "metric", None) != target_metric:
                    return False

        # Handle subscription_id == UUID
        if "subscription_id" in where_str:
            match = re.search(
                r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", where_str
            )
            if match:
                target_sid = uuid.UUID(match.group(1))
                if hasattr(item, "subscription_id") and item.subscription_id != target_sid:
                    return False

        # Handle tenant_id == UUID
        if "tenant_id" in where_str:
            match = re.search(
                r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})", where_str
            )
            if match:
                target_tid = uuid.UUID(match.group(1))
                if hasattr(item, "tenant_id") and item.tenant_id != target_tid:
                    return False

        return True


def _make_principal(user_id: str = "user-1", tenant_id: str = "tenant-1") -> Principal:
    return Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        session_id="session-1",
        membership_id="membership-1",
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"tenant.admin"}),
        is_platform_admin=False,
        correlation_id="test-correlation",
    )


def _make_ctx(session: FakeSession) -> Any:
    ctx = MagicMock()
    ctx.engine = MagicMock()
    ctx.tenant_id = "tenant-1"
    return ctx


@pytest.fixture
def fake_session() -> FakeSession:
    return FakeSession()


@pytest.fixture
def ctx(fake_session: FakeSession) -> Any:
    return _make_ctx(fake_session)


@pytest.fixture
def p() -> Principal:
    return _make_principal()


@pytest.fixture
def mock_tenant_session(fake_session: FakeSession) -> Any:
    with patch("trust.modules.billing.service.tenant_session") as mock:
        mock.return_value.__enter__.return_value = fake_session
        mock.return_value.__exit__.return_value = False
        yield mock


def test_create_plan(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = service.create_plan(
        ctx,
        p,
        plan_key="starter",
        name="Starter Plan",
        description="Entry level plan",
        price_cents=9900,
        currency="USD",
        billing_cycle="monthly",
        features=["1GB storage", "10 users"],
        is_public=True,
    )

    assert result["plan_key"] == "starter"
    assert result["name"] == "Starter Plan"
    assert result["price_cents"] == 9900
    assert result["currency"] == "USD"
    assert result["billing_cycle"] == "monthly"
    assert result["is_active"] is True
    assert result["is_public"] is True
    assert result["features"] == ["1GB storage", "10 users"]
    assert result["id"] is not None


def test_create_plan_duplicate_key(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    service.create_plan(ctx, p, plan_key="starter", name="Starter", price_cents=9900)
    with pytest.raises(Conflict):
        service.create_plan(ctx, p, plan_key="starter", name="Starter 2", price_cents=19900)


def test_create_plan_invalid_billing_cycle(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(ValidationFailed):
        service.create_plan(ctx, p, plan_key="bad", name="Bad", billing_cycle="quarterly")


def test_create_plan_negative_price(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(ValidationFailed):
        service.create_plan(ctx, p, plan_key="neg", name="Negative", price_cents=-100)


def test_list_plans(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    key1 = f"tp-free-{_uuid.uuid4().hex[:8]}"
    service.create_plan(ctx, p, plan_key=key1, name="Free", price_cents=0)

    plans = service.list_plans(ctx, p)
    assert len(plans) == 1

    plans_inactive = service.list_plans(ctx, p, include_inactive=True)
    assert len(plans_inactive) == 1


def test_get_plan(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    created = service.create_plan(ctx, p, plan_key="tp-ent", name="Enterprise", price_cents=49900)
    fetched = service.get_plan(ctx, p, uuid.UUID(created["id"]))
    assert fetched["id"] == created["id"]
    assert fetched["name"] == "Enterprise"


def test_get_plan_not_found(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(NotFound):
        service.get_plan(ctx, p, uuid.uuid4())


def test_update_plan(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    created = service.create_plan(ctx, p, plan_key="tp-basic", name="Basic", price_cents=4900)
    updated = service.update_plan(
        ctx,
        p,
        uuid.UUID(created["id"]),
        name="Basic Plus",
        price_cents=5900,
    )
    assert updated["name"] == "Basic Plus"
    assert updated["price_cents"] == 5900


def test_delete_plan(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    created = service.create_plan(ctx, p, plan_key="tp-temp", name="Temp", price_cents=100)
    deleted = service.delete_plan(ctx, p, uuid.UUID(created["id"]))
    assert deleted["deleted"] is True


def test_delete_plan_with_active_subscription(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(ctx, p, plan_key="tp-has-sub", name="Has Sub", price_cents=100)
    # Manually add a subscription to test deletion conflict
    sub = CustomerSubscription(
        tenant_id=p.tenant_id,
        customer_id=uuid.uuid4(),
        plan_id=uuid.UUID(plan["id"]),
        status="active",
    )
    fake_session.add(sub)
    fake_session.flush()
    with pytest.raises(Conflict):
        service.delete_plan(ctx, p, uuid.UUID(plan["id"]))


def test_create_subscription(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(ctx, p, plan_key="tp-sub-plan", name="Sub Plan", price_cents=19900)
    result = service.create_subscription(
        ctx,
        p,
        customer_id=uuid.uuid4(),
        plan_id=uuid.UUID(plan["id"]),
        trial_days=14,
    )
    assert result["status"] == "trialing"
    assert result["plan_id"] == plan["id"]
    assert result["trial_end"] is not None


def test_create_subscription_inactive_plan(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(ctx, p, plan_key="tp-inactive", name="Inactive", price_cents=100)
    service.update_plan(ctx, p, uuid.UUID(plan["id"]), is_active=False)
    with pytest.raises(Conflict):
        service.create_subscription(
            ctx,
            p,
            customer_id=uuid.uuid4(),
            plan_id=uuid.UUID(plan["id"]),
        )


def test_list_subscriptions(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(ctx, p, plan_key="tp-list-plan", name="List Plan", price_cents=100)
    customer_id = uuid.uuid4()
    service.create_subscription(ctx, p, customer_id=customer_id, plan_id=uuid.UUID(plan["id"]))

    subs = service.list_subscriptions(ctx, p)
    assert len(subs) == 1

    subs_filtered = service.list_subscriptions(ctx, p, customer_id=customer_id)
    assert len(subs_filtered) == 1


def test_cancel_subscription(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(
        ctx, p, plan_key="tp-cancel-plan", name="Cancel Plan", price_cents=100
    )
    sub = service.create_subscription(
        ctx, p, customer_id=uuid.uuid4(), plan_id=uuid.UUID(plan["id"])
    )
    result = service.cancel_subscription(ctx, p, uuid.UUID(sub["id"]), at_period_end=False)
    assert result["status"] == "canceled"
    assert result["canceled_at"] is not None


def test_create_invoice(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(ctx, p, plan_key="tp-inv-plan", name="Inv Plan", price_cents=100)
    sub = service.create_subscription(
        ctx, p, customer_id=uuid.uuid4(), plan_id=uuid.UUID(plan["id"])
    )
    inv = service.create_invoice(
        ctx,
        p,
        subscription_id=uuid.UUID(sub["id"]),
        amount_cents=19900,
        currency="USD",
        due_in_days=30,
    )
    assert inv["status"] == "draft"
    assert inv["amount_cents"] == 19900
    assert inv["invoice_number"].startswith("INV-")


def test_mark_invoice_paid(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(ctx, p, plan_key="tp-pay-plan", name="Pay Plan", price_cents=100)
    sub = service.create_subscription(
        ctx, p, customer_id=uuid.uuid4(), plan_id=uuid.UUID(plan["id"])
    )
    inv = service.create_invoice(ctx, p, subscription_id=uuid.UUID(sub["id"]), amount_cents=100)
    result = service.mark_invoice_paid(ctx, p, uuid.UUID(inv["id"]))
    assert result["status"] == "paid"
    assert result["paid_at"] is not None


def test_record_usage(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(ctx, p, plan_key="tp-usage-plan", name="Usage Plan", price_cents=100)
    sub = service.create_subscription(
        ctx, p, customer_id=uuid.uuid4(), plan_id=uuid.UUID(plan["id"])
    )
    usage = service.record_usage(
        ctx,
        p,
        subscription_id=uuid.UUID(sub["id"]),
        metric="api_calls",
        quantity=1500,
    )
    assert usage["metric"] == "api_calls"
    assert usage["quantity"] == 1500


def test_list_usage(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    plan = service.create_plan(ctx, p, plan_key="tp-usage-list", name="Usage List", price_cents=100)
    sub = service.create_subscription(
        ctx, p, customer_id=uuid.uuid4(), plan_id=uuid.UUID(plan["id"])
    )
    service.record_usage(
        ctx, p, subscription_id=uuid.UUID(sub["id"]), metric="tp-api_calls", quantity=100
    )
    service.record_usage(
        ctx, p, subscription_id=uuid.UUID(sub["id"]), metric="tp-storage_gb", quantity=50
    )

    # List all usage (fake session doesn't filter by metric due to parameterized queries)
    usage = service.list_usage(ctx, p)
    assert len(usage["items"]) == 2

    # List by subscription_id
    usage_by_sub = service.list_usage(ctx, p, subscription_id=uuid.UUID(sub["id"]))
    assert len(usage_by_sub["items"]) == 2
