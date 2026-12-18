"""Deadline reminders for privacy incidents and DSARs (issue 36)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import text
from trust.modules.notifications.events import privacy_deadline_subscription
from trust.modules.privacy_compliance.reminders import (
    parse_reminder_hours,
    run_deadline_reminder_sweep,
    threshold_for,
)
from trust.platform.context import build_context
from trust.shared.settings import Settings

from tests.integration.conftest import Api

pytestmark = pytest.mark.integration

P = "/api/v1/privacy"


def test_threshold_and_hours_parsing() -> None:
    hours = (24, 4)
    assert threshold_for(48, hours) is None
    assert threshold_for(20, hours) == "t-24h"
    assert threshold_for(3.5, hours) == "t-4h"  # most urgent crossed threshold only
    assert threshold_for(-0.1, hours) == "overdue"
    assert parse_reminder_hours("24, 4,x,0,-3") == (4, 24)
    assert parse_reminder_hours("") == (24, 4)


def _ctx(databases: Any) -> Any:
    return build_context(
        Settings(
            app_env="test",
            jwt_secret="test-secret-please-change-0123456789",
            vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        ),
        databases.app,
        event_subscriptions=[privacy_deadline_subscription()],
    )


def _incident(api: Api, h: dict[str, str]) -> dict[str, Any]:
    r = api.client.post(
        f"{P}/incidents",
        headers=h,
        json={"title": "Laptop lost", "description": "Unencrypted", "severity": "high"},
    )
    assert r.status_code == 201, r.text
    return dict(r.json())


def _reminders(api: Api, h: dict[str, str]) -> list[dict[str, Any]]:
    r = api.client.get("/api/v1/notifications/", headers=h)
    assert r.status_code == 200, r.text
    return [
        n for n in r.json()["items"] if n.get("source_module") == "privacy_compliance"
    ]


def test_incident_reminders_fire_once_per_threshold_and_stop_when_notified(
    api: Api, databases: Any
) -> None:
    officer = api.provision_compliance_officer(databases, api.signup("Reminders Org"))
    stranger = api.provision_compliance_officer(
        databases, api.signup("Reminders Other Org")
    )
    inc = _incident(api, officer.auth)
    deadline = datetime.fromisoformat(inc["notification_deadline"])
    ctx = _ctx(databases)
    tid = uuid.UUID(officer.tenant_id)

    # Far from the deadline: nothing.
    assert (
        run_deadline_reminder_sweep(ctx, tid, now=deadline - timedelta(hours=60)) == 0
    )
    assert _reminders(api, officer.auth) == []

    # 20h left crosses the 24h threshold: exactly one reminder, however often we sweep.
    near = deadline - timedelta(hours=20)
    assert run_deadline_reminder_sweep(ctx, tid, now=near) == 1
    assert run_deadline_reminder_sweep(ctx, tid, now=near) == 0
    got = _reminders(api, officer.auth)
    assert len(got) == 1 and got[0]["kind"] == "warning"
    assert got[0]["action_url"] == "/compliance/incidents"

    # 3h left crosses 4h: a second, distinct reminder. Then overdue: a third.
    assert run_deadline_reminder_sweep(ctx, tid, now=deadline - timedelta(hours=3)) == 1
    assert run_deadline_reminder_sweep(ctx, tid, now=deadline + timedelta(hours=1)) == 1
    assert run_deadline_reminder_sweep(ctx, tid, now=deadline + timedelta(hours=2)) == 0
    kinds = sorted(n["kind"] for n in _reminders(api, officer.auth))
    assert kinds == ["error", "warning", "warning"]

    # Another tenant's compliance officer never sees them.
    assert _reminders(api, stranger.auth) == []

    # A notified incident stops reminding.
    other = _incident(api, officer.auth)
    oid = other["id"]
    h = officer.auth
    api.client.post(
        f"{P}/incidents/{oid}/assess", headers=h, json={"data_categories": ["email"]}
    )
    api.client.post(
        f"{P}/incidents/{oid}/decide-notification",
        headers=h,
        json={"notification_required": True, "reason": "Personal data exposed"},
    )
    done = api.client.post(
        f"{P}/incidents/{oid}/mark-notified",
        headers=h,
        json={"notified_at": datetime.now(UTC).isoformat(), "reference": "REG-1"},
    )
    assert done.status_code == 200 and done.json()["status"] == "notified"
    before = len(_reminders(api, h))
    # Weeks later the first incident (still open) is long overdue and already reminded;
    # the notified one must raise nothing.
    run_deadline_reminder_sweep(ctx, tid, now=datetime.now(UTC) + timedelta(days=30))
    after = _reminders(api, h)
    assert len(after) == before
    assert all(str(oid)[:8] not in n["title"] for n in after)


def test_dsar_due_date_reminders_go_to_request_managers(
    api: Api, databases: Any
) -> None:
    officer = api.provision_compliance_officer(
        databases, api.signup("Reminders DSAR Org")
    )
    r = api.client.post(
        f"{P}/requests",
        headers=officer.auth,
        json={
            "request_number": "DSAR-REM-1",
            "kind": "access",
            "subject_ref": "subject:rem-1",
        },
    )
    assert r.status_code == 201, r.text
    rid = r.json()["id"]
    due = datetime.now(UTC) + timedelta(hours=10)
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE privacy_request SET due_at = :d WHERE id = :i"),
            {"d": due, "i": rid},
        )
    ctx = _ctx(databases)
    tid = uuid.UUID(officer.tenant_id)
    assert run_deadline_reminder_sweep(ctx, tid) == 1
    assert run_deadline_reminder_sweep(ctx, tid) == 0
    got = _reminders(api, officer.auth)
    assert len(got) == 1
    assert "DSAR-REM-1" in got[0]["title"]
    assert got[0]["action_url"] == f"/compliance/requests/{rid}"
