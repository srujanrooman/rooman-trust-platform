"""Unit tests for Standalone Calendar module (B-08)."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.modules.calendar import service as cal_service
from trust.modules.calendar.models import CalendarEvent
from trust.platform.authorization.policy import Principal
from trust.shared.errors import NotFound, ValidationFailed


def _principal() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"contract.read"}),
        is_platform_admin=False,
        correlation_id="test",
    )


def test_create_and_validate_calendar_event() -> None:
    p = _principal()
    session = MagicMock()
    now = datetime.now(UTC)

    @contextmanager
    def fake_ts(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.modules.calendar.service.tenant_session", side_effect=fake_ts),
        patch("trust.modules.calendar.service.record_tenant_event"),
    ):
        ev = cal_service.create_event(
            MagicMock(),
            p,
            title="SOC 2 Audit Prep",
            start_at=now,
            end_at=now + timedelta(hours=1),
            event_type="meeting",
            recurrence_rule="weekly",
            reminder_minutes_before=30,
        )
        assert ev["title"] == "SOC 2 Audit Prep"
        assert ev["event_type"] == "meeting"
        assert ev["recurrence_rule"] == "weekly"

        with pytest.raises(ValidationFailed):
            cal_service.create_event(
                MagicMock(),
                p,
                title="Bad range",
                start_at=now,
                end_at=now - timedelta(hours=1),
            )

        with pytest.raises(ValidationFailed):
            cal_service.create_event(
                MagicMock(),
                p,
                title="Bad type",
                start_at=now,
                event_type="unknown",
            )


def test_update_and_delete_calendar_event() -> None:
    p = _principal()
    now = datetime.now(UTC)
    ev = CalendarEvent(
        id=uuid.uuid4(),
        tenant_id=p.tenant_id,
        owner_id=p.user_id,
        title="Contract Renewal",
        description=None,
        event_type="renewal",
        start_at=now,
        end_at=None,
        all_day=False,
        recurrence_rule="none",
        reminder_minutes_before=None,
        source_module="contracts",
        source_id="c-1",
        status="scheduled",
        created_at=now,
        updated_at=now,
    )
    session = MagicMock()
    session.execute.return_value.scalar_one_or_none.return_value = ev

    @contextmanager
    def fake_ts(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.modules.calendar.service.tenant_session", side_effect=fake_ts),
        patch("trust.modules.calendar.service.record_tenant_event"),
    ):
        updated = cal_service.update_event(MagicMock(), p, ev.id, status="completed")
        assert updated["status"] == "completed"

        deleted = cal_service.delete_event(MagicMock(), p, ev.id)
        assert deleted == {"deleted": True, "id": str(ev.id)}

        session.execute.return_value.scalar_one_or_none.return_value = None
        with pytest.raises(NotFound):
            cal_service.get_event(MagicMock(), p, ev.id)
