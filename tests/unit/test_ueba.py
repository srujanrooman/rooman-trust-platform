"""Unit tests for UEBA (User and Entity Behavior Analytics) service."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.platform.authorization.policy import Principal
from trust.platform.security_audit import ueba_service as ue_service
from trust.platform.security_audit.ueba_models import UebaAnomaly, UebaBaseline
from trust.shared.errors import NotFound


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

    def all(self) -> list[Any]:
        return list(self._items)


class FakeSession:
    def __init__(self) -> None:
        self._baselines: dict[str, UebaBaseline] = {}
        self._anomalies: dict[str, UebaAnomaly] = {}
        self._events: list[Any] = []
        self.committed = False

    def add(self, obj: Any) -> None:
        if isinstance(obj, UebaBaseline):
            if obj.id is None:
                import uuid as _uuid

                obj.id = _uuid.uuid4()
            self._baselines[str(obj.id)] = obj
        elif isinstance(obj, UebaAnomaly):
            if obj.id is None:
                import uuid as _uuid

                obj.id = _uuid.uuid4()
            self._anomalies[str(obj.id)] = obj

    def flush(self) -> None:
        self.committed = True

    def get(self, klass: Any, id: Any) -> Any:
        if klass is UebaBaseline:
            return self._baselines.get(str(id))
        if klass is UebaAnomaly:
            return self._anomalies.get(str(id))
        return None

    def execute(self, stmt: Any) -> FakeResult:
        return FakeResult(self._match(stmt))

    def scalar(self, stmt: Any) -> Any:
        items = self._match(stmt)
        return items[0] if items else None

    def scalars(self, stmt: Any) -> FakeScalars:
        return FakeScalars(self._match(stmt))

    def delete(self, obj: Any) -> None:
        if isinstance(obj, UebaBaseline):
            self._baselines.pop(str(obj.id), None)
        elif isinstance(obj, UebaAnomaly):
            self._anomalies.pop(str(obj.id), None)

    def _match(self, stmt: Any) -> list[Any]:
        stmt_str = str(stmt)
        if "ueba_baseline" in stmt_str:
            return list(self._baselines.values())
        if "ueba_anomaly" in stmt_str:
            return list(self._anomalies.values())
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
    with patch("trust.platform.security_audit.ueba_service.tenant_session") as mock:
        mock.return_value.__enter__.return_value = fake_session
        mock.return_value.__exit__.return_value = False
        yield mock


def test_compute_baselines(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = ue_service.compute_baselines(ctx, p, lookback_days=30)
    assert result["tenant_id"] == "tenant-1"
    assert result["baselines_computed"] >= 0
    assert result["lookback_days"] == 30


def test_detect_anomalies(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = ue_service.detect_anomalies(ctx, p, lookback_days=7, z_score_threshold=3.0)
    assert result["tenant_id"] == "tenant-1"
    assert result["lookback_days"] == 7
    assert result["z_score_threshold"] == 3.0
    assert "anomalies" in result


def test_list_anomalies(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = ue_service.list_anomalies(ctx, p)
    assert "items" in result
    assert result["limit"] == 50
    assert result["offset"] == 0


def test_get_anomaly_not_found(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    import uuid as _uuid

    with pytest.raises(NotFound):
        ue_service.get_anomaly(ctx, p, str(_uuid.uuid4()))


def test_get_ueba_summary(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = ue_service.get_ueba_summary(ctx, p)
    assert result["tenant_id"] == "tenant-1"
    assert result["total_baselines"] >= 0
    assert result["total_anomalies"] >= 0


def test_ueba_summary_zero(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = ue_service.get_ueba_summary(ctx, p)
    assert result["total_baselines"] == 0
    assert result["total_anomalies"] == 0
    assert result["unresolved_anomalies"] == 0
    assert result["critical_anomalies"] == 0
    assert result["high_anomalies"] == 0
