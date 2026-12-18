"""Calendar event listing: paging, stable ordering and bounds."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from tests.integration.conftest import Api

pytestmark = pytest.mark.integration


def _create(api: Api, headers: dict[str, str], title: str, start: datetime) -> str:
    r = api.client.post(
        "/api/v1/calendar/events",
        headers=headers,
        json={"title": title, "start_at": start.isoformat()},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_calendar_events_are_paged_with_stable_order_and_bounds(api: Api) -> None:
    owner = api.signup("Calendar Paging Org")
    headers = owner.auth
    base = datetime.now(UTC) + timedelta(days=1)

    def get(query: str = ""):  # type: ignore[no-untyped-def]
        return api.client.get(f"/api/v1/calendar/events{query}", headers=headers)

    # Three events share one start time (tie-break by id), two have distinct times.
    ids = {_create(api, headers, f"Same {i}", base) for i in range(3)}
    early = _create(api, headers, "Early", base - timedelta(hours=1))
    late = _create(api, headers, "Late", base + timedelta(hours=1))
    expected_all = ids | {early, late}

    default = get().json()
    assert default["total"] == 5 and default["limit"] == 100 and default["offset"] == 0
    assert len(default["items"]) == 5
    assert default["items"][0]["id"] == early and default["items"][-1]["id"] == late

    # Walk the whole set one row at a time: nothing repeats, nothing is skipped.
    walked: list[str] = []
    for offset in range(5):
        page = get(f"?limit=1&offset={offset}").json()
        assert page["total"] == 5 and page["limit"] == 1 and page["offset"] == offset
        walked += [e["id"] for e in page["items"]]
    assert len(walked) == 5 and set(walked) == expected_all
    assert walked == [e["id"] for e in default["items"]]  # same order as the unpaged list

    assert get("?limit=2&offset=4").json()["items"][0]["id"] == late
    assert get("?limit=2&offset=9").json()["items"] == []

    # total reflects the filter, not the page
    filtered = api.client.get(
        "/api/v1/calendar/events",
        headers=headers,
        params={"start_from": (base + timedelta(minutes=30)).isoformat(), "limit": 1},
    ).json()
    assert filtered["total"] == 1 and filtered["items"][0]["id"] == late

    for bad in ("?limit=0", "?limit=501", "?offset=-1"):
        assert get(bad).status_code == 422, bad


def test_calendar_events_are_tenant_scoped(api: Api) -> None:
    a = api.signup("Calendar Paging Tenant A")
    b = api.signup("Calendar Paging Tenant B")
    _create(api, a.auth, "A only", datetime.now(UTC) + timedelta(days=2))
    theirs = api.client.get("/api/v1/calendar/events", headers=b.auth).json()
    assert theirs["total"] == 0 and theirs["items"] == []
