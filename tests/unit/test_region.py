"""Unit tests for the multi-region / data residency service."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.platform.authorization.policy import Principal
from trust.platform.tenancy import region as region_service
from trust.platform.tenancy.models import Region, Tenant
from trust.shared.errors import Conflict, Forbidden, NotFound


class FakeScalars:
    def __init__(self, items: list[Any]) -> None:
        self._items = list(items)

    def first(self) -> Any:
        return self._items[0] if self._items else None

    def all(self) -> list[Any]:
        return list(self._items)


class FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = list(items)

    def scalars(self) -> FakeScalars:
        return FakeScalars(self._items)

    def scalar(self) -> Any:
        return self._items[0] if self._items else None

    def scalar_one_or_none(self) -> Any:
        if len(self._items) == 1:
            return self._items[0]
        return None


class FakeSession:
    """In-memory fake session for testing region service logic."""

    def __init__(self) -> None:
        self._regions: dict[str, Region] = {}
        self._tenants: dict[str, Tenant] = {}

    def add(self, obj: Any) -> None:
        if isinstance(obj, Region):
            if obj.id is None:
                import uuid as _uuid

                obj.id = _uuid.uuid4()
            self._regions[str(obj.id)] = obj
        elif isinstance(obj, Tenant):
            if obj.id is None:
                import uuid as _uuid

                obj.id = _uuid.uuid4()
            self._tenants[str(obj.id)] = obj

    def flush(self) -> None:
        pass

    def get(self, klass: Any, id: Any) -> Any:
        if klass is Region:
            return self._regions.get(str(id))
        if klass is Tenant:
            return self._tenants.get(str(id))
        return None

    def execute(self, stmt: Any) -> FakeResult:
        return FakeResult(self._match(stmt))

    def scalar(self, stmt: Any) -> Any:
        items = self._match(stmt)
        return items[0] if items else None

    def scalars(self, stmt: Any) -> FakeScalars:
        return FakeScalars(self._match(stmt))

    def delete(self, obj: Any) -> None:
        if isinstance(obj, Region):
            self._regions.pop(str(obj.id), None)
        elif isinstance(obj, Tenant):
            self._tenants.pop(str(obj.id), None)

    def _match(self, stmt: Any) -> list[Any]:
        stmt_str = str(stmt)
        if "region" in stmt_str.lower() and "tenant" not in stmt_str.lower():
            return list(self._regions.values())
        if "tenant" in stmt_str.lower():
            return list(self._tenants.values())
        return []


def _make_principal(user_id: str = "user-1", tenant_id: str = "tenant-1") -> Principal:
    return Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        session_id="session-1",
        membership_id="membership-1",
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"tenant.admin", "document.read"}),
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
    with patch("trust.platform.tenancy.region.tenant_session") as mock:
        mock.return_value.__enter__.return_value = fake_session
        mock.return_value.__exit__.return_value = False
        yield mock


def test_create_region(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = region_service.create_region(
        ctx,
        p,
        region_code="us-east-1",
        display_name="US East",
        provider="aws",
        endpoint_url="https://s3.us-east-1.amazonaws.com",
    )
    assert result["region_code"] == "us-east-1"
    assert result["display_name"] == "US East"
    assert result["provider"] == "aws"
    assert result["is_enabled"] is True
    assert result["id"] is not None


def test_create_region_duplicate(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    with pytest.raises(Conflict):
        region_service.create_region(
            ctx, p, region_code="us-east-1", display_name="US East 2", provider="aws"
        )


def test_list_regions(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    r1 = Region(
        id=_uuid.uuid4(),
        region_code="us-east-1",
        display_name="US East",
        provider="aws",
    )
    r2 = Region(
        id=_uuid.uuid4(),
        region_code="eu-west-1",
        display_name="EU West",
        provider="aws",
    )
    fake_session.add(r1)
    fake_session.add(r2)

    regions = region_service.list_regions(ctx, p)
    assert len(regions) == 2
    codes = {r["region_code"] for r in regions}
    assert codes == {"us-east-1", "eu-west-1"}


def test_get_region(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    created = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    fetched = region_service.get_region(ctx, p, created["id"])
    assert fetched["id"] == created["id"]
    assert fetched["region_code"] == "us-east-1"


def test_get_region_not_found(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    with pytest.raises(NotFound):
        region_service.get_region(ctx, p, str(_uuid.uuid4()))


def test_update_region(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    created = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    updated = region_service.update_region(
        ctx,
        p,
        created["id"],
        display_name="US East 2",
    )
    assert updated["display_name"] == "US East 2"


def test_delete_region(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    created = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    deleted = region_service.delete_region(ctx, p, created["id"])
    assert deleted["deleted"] is True


def test_delete_region_with_tenants(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    region = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    tenant = Tenant(
        id=_uuid.uuid4(),
        slug="test-tenant",
        name="Test Tenant",
        status="active",
        region_id=region["id"],
    )
    fake_session.add(tenant)
    fake_session.flush()

    with pytest.raises(Conflict):
        region_service.delete_region(ctx, p, region["id"])


def test_assign_region(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    region = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    tenant = Tenant(
        id=_uuid.uuid4(),
        slug="test-tenant",
        name="Test Tenant",
        status="active",
    )
    fake_session.add(tenant)
    fake_session.flush()

    result = region_service.assign_region(ctx, p, str(tenant.id), str(region["id"]))
    assert result["tenant_id"] == str(tenant.id)
    assert result["region_id"] == str(region["id"])
    assert result["region_code"] == "us-east-1"


def test_get_tenant_region(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    region = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    tenant = Tenant(
        id=_uuid.uuid4(),
        slug="test-tenant",
        name="Test Tenant",
        status="active",
        region_id=region["id"],
    )
    fake_session.add(tenant)
    fake_session.flush()

    result = region_service.get_tenant_region(ctx, p, str(tenant.id))
    assert result["region_code"] == "us-east-1"


def test_get_tenant_region_none(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    tenant = Tenant(
        id=_uuid.uuid4(),
        slug="test-tenant",
        name="Test Tenant",
        status="active",
    )
    fake_session.add(tenant)
    fake_session.flush()

    result = region_service.get_tenant_region(ctx, p, str(tenant.id))
    assert result is None


def test_check_residency_allowed_same_region(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    region = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    tenant = Tenant(
        id=_uuid.uuid4(),
        slug="test-tenant",
        name="Test Tenant",
        status="active",
        region_id=region["id"],
    )
    fake_session.add(tenant)
    fake_session.flush()

    p2 = Principal(
        user_id=p.user_id,
        tenant_id=str(tenant.id),
        session_id=p.session_id,
        membership_id=p.membership_id,
        kind=p.kind,
        user_kind=p.user_kind,
        vendor_id=p.vendor_id,
        permissions=p.permissions,
        is_platform_admin=p.is_platform_admin,
        correlation_id=p.correlation_id,
    )

    result = region_service.check_residency_allowed(ctx, p2, "us-east-1")
    assert result is True


def test_check_residency_denied_cross_region(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    region = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    tenant = Tenant(
        id=_uuid.uuid4(),
        slug="test-tenant",
        name="Test Tenant",
        status="active",
        region_id=region["id"],
    )
    fake_session.add(tenant)
    fake_session.flush()

    p2 = Principal(
        user_id=p.user_id,
        tenant_id=str(tenant.id),
        session_id=p.session_id,
        membership_id=p.membership_id,
        kind=p.kind,
        user_kind=p.user_kind,
        vendor_id=p.vendor_id,
        permissions=p.permissions,
        is_platform_admin=p.is_platform_admin,
        correlation_id=p.correlation_id,
    )

    with pytest.raises(Forbidden):
        region_service.check_residency_allowed(ctx, p2, "eu-west-1")


def test_check_residency_no_region_assigned(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    tenant = Tenant(
        id=_uuid.uuid4(),
        slug="test-tenant",
        name="Test Tenant",
        status="active",
    )
    fake_session.add(tenant)
    fake_session.flush()

    p2 = Principal(
        user_id=p.user_id,
        tenant_id=str(tenant.id),
        session_id=p.session_id,
        membership_id=p.membership_id,
        kind=p.kind,
        user_kind=p.user_kind,
        vendor_id=p.vendor_id,
        permissions=p.permissions,
        is_platform_admin=p.is_platform_admin,
        correlation_id=p.correlation_id,
    )

    # No region assigned: should allow all
    result = region_service.check_residency_allowed(ctx, p2, "us-east-1")
    assert result is True


def test_get_tenant_region_code(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:

    region = region_service.create_region(
        ctx, p, region_code="us-east-1", display_name="US East", provider="aws"
    )
    tenant = Tenant(
        id=p.tenant_id,  # Use the same tenant_id as the principal
        slug="test-tenant",
        name="Test Tenant",
        status="active",
        region_id=region["id"],
    )
    fake_session.add(tenant)
    fake_session.flush()

    code = region_service.get_tenant_region_code(ctx, p)
    assert code == "us-east-1"
