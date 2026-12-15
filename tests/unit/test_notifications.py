"""Unit tests for the Notification Center service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.modules.notifications import service
from trust.modules.notifications.models import Notification, NotificationPreference
from trust.platform.authorization.policy import Principal
from trust.shared.errors import NotFound, ValidationFailed


class FakeScalars:
    """In-memory fake for scalars() results with simple WHERE filtering."""

    def __init__(self, items: list[Any]) -> None:
        self._items = list(items)
        self._index = 0

    def first(self) -> Any:
        return self._items[0] if self._items else None

    def all(self) -> list[Any]:
        return list(self._items)


class FakeResult:
    """Fake for execute() results."""

    def __init__(self, items: list[Any]) -> None:
        self._items = list(items)

    def scalars(self) -> FakeScalars:
        return FakeScalars(self._items)

    def scalar(self) -> Any:
        items = self.scalars().all()
        return items[0] if items else None

    def first(self) -> Any:
        items = self.scalars().all()
        return items[0] if items else None


class FakeSession:
    """In-memory fake session for testing notification service logic."""

    def __init__(self) -> None:
        self._notifications: list[Notification] = []
        self._preferences: list[NotificationPreference] = []
        self._deleted_notification_ids: list[uuid.UUID] = []
        self.committed = False

    def add(self, obj: Any) -> None:
        if isinstance(obj, Notification):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self._notifications.append(obj)
        elif isinstance(obj, NotificationPreference):
            if obj.id is None:
                obj.id = uuid.uuid4()
            self._preferences.append(obj)

    def flush(self) -> None:
        self.committed = True

    def get(self, klass: Any, id: Any) -> Any:
        if klass is Notification:
            for n in self._notifications:
                if n.id == id:
                    return n
            return None
        if klass is NotificationPreference:
            for p in self._preferences:
                if p.user_id == id[0] and p.kind == id[1]:
                    return p
            return None
        return None

    def execute(self, stmt: Any) -> FakeResult:
        items = self._evaluate(stmt)
        return FakeResult(items)

    def scalar(self, stmt: Any) -> Any:
        items = self._evaluate(stmt)
        return items[0] if items else None

    def scalars(self, stmt: Any) -> FakeScalars:
        items = self._evaluate(stmt)
        return FakeScalars(items)

    def delete(self, obj: Any) -> None:
        if isinstance(obj, Notification):
            self._deleted_notification_ids.append(obj.id)
            self._notifications = [n for n in self._notifications if n.id != obj.id]
        elif isinstance(obj, NotificationPreference):
            self._preferences = [
                p
                for p in self._preferences
                if not (p.user_id == obj.user_id and p.kind == obj.kind)
            ]

    def _evaluate(self, stmt: Any) -> list[Any]:
        params = stmt.compile().params
        descriptions = stmt.column_descriptions
        entity = descriptions[0].get("entity") if descriptions else None
        candidates = self._preferences if entity is NotificationPreference else self._notifications
        results: list[Any] = []
        for item in candidates:
            if any(
                key in params and getattr(item, attr, None) != params[key]
                for key, attr in (
                    ("user_id_1", "user_id"),
                    ("kind_1", "kind"),
                    ("status_1", "status"),
                )
            ):
                continue
            if (
                isinstance(item, Notification)
                and item.expires_at is not None
                and item.expires_at <= datetime.now(UTC)
            ):
                continue
            results.append(item)
        return results


def _make_principal(
    user_id: str = "22222222-2222-2222-2222-222222222222",
    tenant_id: str = "11111111-1111-1111-1111-111111111111",
) -> Principal:
    return Principal(
        user_id=uuid.UUID(user_id),
        tenant_id=uuid.UUID(tenant_id),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"document.write", "document.read"}),
        is_platform_admin=False,
        correlation_id="test-correlation",
    )


def _make_ctx(session: FakeSession) -> Any:
    ctx = MagicMock()
    ctx.engine = MagicMock()
    ctx.tenant_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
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
    with patch("trust.modules.notifications.service.tenant_session") as mock:
        # tenant_session is a context manager; make it return the fake session
        mock.return_value.__enter__.return_value = fake_session
        mock.return_value.__exit__.return_value = False
        yield mock


def test_create_notification(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = service.create_notification(
        ctx,
        p,
        user_id=p.user_id,
        title="Hello",
        body="This is a test notification",
        kind="info",
    )

    assert result["title"] == "Hello"
    assert result["body"] == "This is a test notification"
    assert result["kind"] == "info"
    assert result["status"] == "unread"
    assert result["is_read"] is False
    assert result["id"] is not None


def test_create_notification_empty_title_rejected(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(ValidationFailed):
        service.create_notification(ctx, p, user_id=p.user_id, title="", body="body")


def test_list_notifications_filters_by_status(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    uid = p.user_id
    n1 = service.create_notification(ctx, p, user_id=uid, title="One", body="b", kind="info")
    n2 = service.create_notification(ctx, p, user_id=uid, title="Two", body="b", kind="warning")

    # Mark one as read
    service.mark_read(ctx, p, uuid.UUID(n1["id"]))

    unread = service.list_notifications(ctx, p, status="unread", include_read=False)
    assert len(unread["items"]) == 1
    assert unread["items"][0]["id"] == n2["id"]

    all_items = service.list_notifications(ctx, p, include_read=True)
    assert len(all_items["items"]) == 2


def test_mark_read(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = service.create_notification(ctx, p, user_id=p.user_id, title="T", body="B")
    assert result["status"] == "unread"

    updated = service.mark_read(ctx, p, uuid.UUID(result["id"]))
    assert updated["status"] == "read"
    assert updated["is_read"] is True


def test_mark_all_read(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    uid = p.user_id
    service.create_notification(ctx, p, user_id=uid, title="One", body="B")
    service.create_notification(ctx, p, user_id=uid, title="Two", body="B")

    result = service.mark_all_read(ctx, p)
    assert result["marked_read"] == 2


def test_unread_count(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    uid = p.user_id
    service.create_notification(ctx, p, user_id=uid, title="One", body="B")
    service.create_notification(ctx, p, user_id=uid, title="Two", body="B")

    count = service.get_unread_count(ctx, p)
    assert count["unread_count"] == 2

    # Mark one as read
    notifs = service.list_notifications(ctx, p, include_read=True)
    service.mark_read(ctx, p, uuid.UUID(notifs["items"][0]["id"]))

    count = service.get_unread_count(ctx, p)
    assert count["unread_count"] == 1


def test_upsert_preference(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    pref = service.upsert_preference(
        ctx, p, kind="info", enabled=True, email_enabled=False, in_app_enabled=True
    )
    assert pref["kind"] == "info"
    assert pref["enabled"] is True
    assert pref["email_enabled"] is False
    assert pref["in_app_enabled"] is True

    # Update existing
    pref2 = service.upsert_preference(ctx, p, kind="info", enabled=False)
    assert pref2["enabled"] is False
    assert pref2["email_enabled"] is False  # unchanged


def test_list_preferences(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    service.upsert_preference(ctx, p, kind="info", enabled=True)
    service.upsert_preference(ctx, p, kind="warning", enabled=False)

    prefs = service.list_preferences(ctx, p)
    kinds = {pref["kind"] for pref in prefs}
    assert kinds == {"info", "warning"}


def test_delete_notification(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = service.create_notification(ctx, p, user_id=p.user_id, title="T", body="B")
    nid = uuid.UUID(result["id"])

    deleted = service.delete_notification(ctx, p, nid)
    assert deleted["deleted"] is True

    with pytest.raises(NotFound):
        service.get_notification(ctx, p, nid)


def test_get_notification_not_found(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(NotFound):
        service.get_notification(ctx, p, uuid.uuid4())


def test_create_notification_invalid_kind(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(ValidationFailed):
        service.create_notification(ctx, p, user_id=p.user_id, title="T", body="B", kind="invalid")


def test_create_notification_title_too_long(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    with pytest.raises(ValidationFailed):
        service.create_notification(ctx, p, user_id=p.user_id, title="x" * 201, body="B")


def test_delete_preference(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    service.upsert_preference(ctx, p, kind="info", enabled=True)
    result = service.delete_preference(ctx, p, "info")
    assert result["deleted"] is True

    with pytest.raises(NotFound):
        service.delete_preference(ctx, p, "info")


def test_mark_read_already_read(
    fake_session: FakeSession, ctx: Any, p: Principal, mock_tenant_session: Any
) -> None:
    result = service.create_notification(ctx, p, user_id=p.user_id, title="T", body="B")
    service.mark_read(ctx, p, uuid.UUID(result["id"]))
    updated = service.mark_read(ctx, p, uuid.UUID(result["id"]))
    assert updated["status"] == "read"
