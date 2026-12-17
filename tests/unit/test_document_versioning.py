"""Unit tests for Document Version Management (B-07): check-in/check-out and version notes."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.modules.documents import library
from trust.modules.documents.models import LibraryDocument, LibraryVersion
from trust.platform.authorization.policy import Principal
from trust.shared.errors import Conflict, Forbidden


def _principal(
    user_id: uuid.UUID, perms: frozenset[str] = frozenset({"document.read", "document.write"})
) -> Principal:
    return Principal(
        user_id=user_id,
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=perms,
        is_platform_admin=False,
        correlation_id="test",
    )


def _doc(owner_id: uuid.UUID, tenant_id: uuid.UUID) -> LibraryDocument:
    now = datetime.now(UTC)
    return LibraryDocument(
        id=uuid.uuid4(),
        tenant_id=tenant_id,
        folder_id=None,
        owner_id=owner_id,
        name="policy.pdf",
        description=None,
        tags=[],
        status="active",
        current_version=1,
        created_at=now,
        updated_at=now,
    )


def test_checkout_and_checkin_lifecycle() -> None:
    user1 = uuid.uuid4()
    user2 = uuid.uuid4()
    p1 = _principal(user1)
    p2 = _principal(user2)
    doc = _doc(user1, p1.tenant_id)
    session = MagicMock()

    @contextmanager
    def fake_ts(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.modules.documents.library.tenant_session", side_effect=fake_ts),
        patch("trust.modules.documents.library._doc", return_value=doc),
        patch("trust.modules.documents.library._audit"),
    ):
        view = library.checkout_document(MagicMock(), p1, doc.id)
        assert view["checked_out_by"] == str(user1)
        assert view["checked_out_at"] is not None

        with pytest.raises(Conflict):
            library.checkout_document(MagicMock(), p2, doc.id)

        with pytest.raises(Forbidden):
            library.checkin_document(MagicMock(), p2, doc.id)

        view_after = library.checkin_document(MagicMock(), p1, doc.id)
        assert view_after["checked_out_by"] is None
        assert view_after["checked_out_at"] is None


def test_admin_can_force_checkin_and_restore_blocked_by_checkout() -> None:
    user1 = uuid.uuid4()
    admin_id = uuid.uuid4()
    p1 = _principal(user1)
    p_admin = _principal(admin_id, frozenset({"document.read", "document.write", "tenant.admin"}))
    doc = _doc(user1, p1.tenant_id)
    doc.checked_out_by = user1
    doc.checked_out_at = datetime.now(UTC)
    session = MagicMock()

    @contextmanager
    def fake_ts(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.modules.documents.library.tenant_session", side_effect=fake_ts),
        patch("trust.modules.documents.library._doc", return_value=doc),
        patch("trust.modules.documents.library._audit"),
    ):
        with pytest.raises(Conflict):
            library.restore(MagicMock(), p_admin, doc.id, 1)

        view_after = library.checkin_document(MagicMock(), p_admin, doc.id)
        assert view_after["checked_out_by"] is None


def test_versions_include_note_and_created_by() -> None:
    user1 = uuid.uuid4()
    p1 = _principal(user1)
    doc = _doc(user1, p1.tenant_id)
    now = datetime.now(UTC)
    ver = LibraryVersion(
        id=uuid.uuid4(),
        tenant_id=p1.tenant_id,
        document_id=doc.id,
        version_no=2,
        storage_key="k",
        sha256="a" * 64,
        content_type="application/pdf",
        size_bytes=1024,
        version_note="Updated Q4 compliance section",
        created_by=user1,
        created_at=now,
    )
    session = MagicMock()
    session.execute.return_value.scalars.return_value = [ver]

    @contextmanager
    def fake_ts(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.modules.documents.library.tenant_session", side_effect=fake_ts),
        patch("trust.modules.documents.library._doc", return_value=doc),
    ):
        items = library.versions(MagicMock(), p1, doc.id)
        assert len(items) == 1
        assert items[0]["version_note"] == "Updated Q4 compliance section"
        assert items[0]["created_by"] == str(user1)
