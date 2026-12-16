"""Unit tests for compliance report generation."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.modules.privacy_compliance.compliance_reports import (
    FRAMEWORKS,
    REPORT_FORMATS,
    generate_report,
    get_report_frameworks,
)
from trust.platform.authorization.policy import Principal
from trust.shared.errors import Forbidden, ValidationFailed


class FakeSession:
    """In-memory fake session for testing compliance report generation."""

    def __init__(self) -> None:
        self._controls: list[Any] = []
        self._evidence: list[Any] = []
        self._assessments: list[Any] = []
        self._inventory: list[Any] = []

    def add(self, obj: Any) -> None:
        pass

    def flush(self) -> None:
        pass

    def get(self, klass: Any, id: Any) -> Any:
        return None

    def execute(self, stmt: Any) -> Any:
        return FakeResult(self._match(stmt))

    def scalar(self, stmt: Any) -> Any:
        items = self._match(stmt)
        return items[0] if items else None

    def scalars(self, stmt: Any) -> Any:
        return FakeScalars(self._match(stmt))

    def delete(self, obj: Any) -> None:
        pass

    def _match(self, stmt: Any) -> list[Any]:
        stmt_str = str(stmt)
        if "compliance_control" in stmt_str:
            return self._controls
        if "evidence_item" in stmt_str:
            return self._evidence
        if "deletion_assessment" in stmt_str:
            return self._assessments
        if "processing_record" in stmt_str:
            return self._inventory
        return []


class FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self) -> Any:
        return FakeScalars(self._items)

    def scalar(self) -> Any:
        return self._items[0] if self._items else None

    def first(self) -> Any:
        return self._items[0] if self._items else None


class FakeScalars:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def first(self) -> Any:
        return self._items[0] if self._items else None

    def all(self) -> list[Any]:
        return list(self._items)


def _make_principal(user_id: str = "user-1", tenant_id: str = "tenant-1") -> Principal:
    return Principal(
        user_id=user_id,
        tenant_id=tenant_id,
        session_id="session-1",
        membership_id="membership-1",
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"privacy.read", "document.write", "document.read"}),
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
    with patch("trust.modules.privacy_compliance.compliance_reports.tenant_session") as mock:
        mock.return_value.__enter__.return_value = fake_session
        mock.return_value.__exit__.return_value = False
        yield mock


def test_frameworks_and_formats() -> None:
    result = get_report_frameworks()
    assert len(result["frameworks"]) == 2
    assert result["frameworks"][0]["id"] == "soc2"
    assert result["frameworks"][1]["id"] == "iso27001"
    assert "json" in result["formats"]
    assert "pdf" in result["formats"]


def test_frameworks_constants() -> None:
    assert "soc2" in FRAMEWORKS
    assert "iso27001" in FRAMEWORKS
    assert "json" in REPORT_FORMATS
    assert "pdf" in REPORT_FORMATS


def test_generate_soc2_report(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = generate_report(
        ctx,
        p,
        framework="soc2",
        framework_version="2024",
        report_format="json",
    )

    assert result["status"] == "completed"
    assert result["framework"] == "soc2"
    assert result["framework_version"] == "2024"
    assert result["report_format"] == "json"
    assert result["tenant_id"] == "tenant-1"
    assert result["generated_by"] == "user-1"
    assert result["row_count"] >= 0
    assert "content" in result
    assert result["content"]["framework"] == "soc2"
    assert result["content"]["summary"]["total_controls"] == 6


def test_generate_iso27001_report(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = generate_report(
        ctx,
        p,
        framework="iso27001",
        framework_version="2022",
        report_format="pdf",
    )

    assert result["status"] == "completed"
    assert result["framework"] == "iso27001"
    assert result["report_format"] == "pdf"
    assert result["content"]["summary"]["total_controls"] == 8


def test_generate_report_unsupported_framework(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(ValidationFailed):
        generate_report(
            ctx, p, framework="invalid", framework_version="2024", report_format="json"
        )


def test_generate_report_unsupported_format(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(ValidationFailed):
        generate_report(
            ctx, p, framework="soc2", framework_version="2024", report_format="xml"
        )


def test_generate_report_with_date_range(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    date_from = datetime(2026, 1, 1, tzinfo=UTC)
    date_to = datetime(2026, 12, 31, tzinfo=UTC)
    result = generate_report(
        ctx,
        p,
        framework="soc2",
        framework_version="2024",
        report_format="json",
        date_from=date_from,
        date_to=date_to,
        filters={"control_category": "Security"},
    )

    assert result["date_from"] == "2026-01-01T00:00:00+00:00"
    assert result["date_to"] == "2026-12-31T00:00:00+00:00"
    assert result["filters_json"] == {"control_category": "Security"}


def test_generate_report_requires_privacy_read(
    fake_session: FakeSession, ctx: Any, mock_tenant_session: Any
) -> None:
    from trust.shared.errors import Forbidden

    p_no_perm = Principal(
        user_id="user-2",
        tenant_id="tenant-1",
        session_id="session-2",
        membership_id="membership-2",
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset(),
        is_platform_admin=False,
        correlation_id="test",
    )

    with pytest.raises(Forbidden):
        generate_report(
            ctx, p_no_perm, framework="soc2", framework_version="2024", report_format="json"
        )
