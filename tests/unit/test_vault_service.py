"""Step 17.3 unit tests: Vault service/grant guards, principal checks, and SecretStr masking."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from unittest.mock import MagicMock

import pytest

from trust.modules.vault import _common, grants, service
from trust.modules.vault._common import normalize_pagination
from trust.modules.vault.router import VaultItemCreateIn
from trust.platform.authorization.policy import Principal
from trust.shared.errors import Forbidden, ValidationFailed


def _principal(
    *,
    perms: set[str],
    kind: str = "human",
    user_kind: str = "internal",
    is_platform_admin: bool = False,
) -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind=kind,
        user_kind=user_kind,
        vendor_id=uuid.uuid4() if user_kind == "external" else None,
        permissions=frozenset(perms),
        is_platform_admin=is_platform_admin,
        correlation_id="cid-unit",
    )


def _dummy_ctx() -> MagicMock:
    ctx = MagicMock()
    ctx.engine = MagicMock()
    return ctx


def test_pagination_and_tag_validation() -> None:
    assert normalize_pagination(100, 0) == (100, 0)
    with pytest.raises(ValidationFailed, match="limit"):
        normalize_pagination(0, 0)
    with pytest.raises(ValidationFailed, match="limit"):
        normalize_pagination(201, 0)
    with pytest.raises(ValidationFailed, match="offset"):
        normalize_pagination(10, -1)

    with pytest.raises(ValidationFailed, match="tags"):
        service._normalize_tags([f"t{i}" for i in range(21)])
    with pytest.raises(ValidationFailed, match="50 characters"):
        service._normalize_tags(["x" * 51])
    assert service._normalize_tags([" Prod ", "prod", "DB"]) == ["prod", "db"]


def test_principal_guards_reject_external_and_non_human_before_db(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    @contextmanager
    def _noop_session(*_args: object, **_kwargs: object):  # type: ignore[no-untyped-def]
        yield MagicMock()

    monkeypatch.setattr(_common, "tenant_session", _noop_session)
    ctx = _dummy_ctx()
    item_id = uuid.uuid4()
    ext = _principal(perms={"vault.item.reveal", "vault.item.request_access"}, user_kind="external")
    svc = _principal(perms={"vault.item.reveal", "vault.item.grant"}, kind="service")

    with pytest.raises(Forbidden, match="external"):
        service.list_items(ctx, ext)
    with pytest.raises(Forbidden, match="external"):
        service.reveal_item_secret(ctx, ext, item_id, justification="incident triage")
    with pytest.raises(Forbidden, match="human"):
        service.reveal_item_secret(ctx, svc, item_id, justification="incident triage")
    with pytest.raises(Forbidden, match="human"):
        grants.request_access(ctx, svc, item_id, justification="need access")
    with pytest.raises(Forbidden, match="human"):
        grants.create_direct_grant(
            ctx, svc, item_id, principal_id=uuid.uuid4(), justification="need access"
        )


def test_self_grant_ttl_justification_and_recovery_guards() -> None:
    ctx = _dummy_ctx()
    granter = _principal(perms={"vault.item.grant"})
    with pytest.raises(Forbidden, match="yourself"):
        grants.create_direct_grant(
            ctx,
            granter,
            uuid.uuid4(),
            principal_id=granter.user_id,
            justification="self grant attempt",
        )

    with pytest.raises(ValidationFailed, match="ttl_hours"):
        grants.create_direct_grant(
            ctx,
            granter,
            uuid.uuid4(),
            principal_id=uuid.uuid4(),
            justification="valid justification",
            ttl_hours=169,
        )

    with pytest.raises(ValidationFailed, match="justification"):
        service.reveal_item_secret(
            ctx,
            _principal(perms={"vault.item.reveal"}),
            uuid.uuid4(),
            justification="bad",
        )

    non_pa = _principal(perms={"vault.item.grant"}, is_platform_admin=False)
    with pytest.raises(Forbidden, match="platform administrator"):
        grants.issue_recovery_grant(
            ctx,
            non_pa,
            tenant_id=uuid.uuid4(),
            item_id=uuid.uuid4(),
            membership_id=uuid.uuid4(),
            justification="valid recovery justification",
            ttl_hours=4,
        )

    pa = _principal(perms=set(), is_platform_admin=True)
    with pytest.raises(ValidationFailed, match="ttl_hours"):
        grants.issue_recovery_grant(
            ctx,
            pa,
            tenant_id=uuid.uuid4(),
            item_id=uuid.uuid4(),
            membership_id=uuid.uuid4(),
            justification="valid recovery justification",
            ttl_hours=5,
        )


def test_secret_str_input_masks_secret_in_repr() -> None:
    payload = VaultItemCreateIn(
        kind="api_key",
        name="stripe",
        secret_value="sk_live_never_echo_me",  # type: ignore[arg-type]
    )
    assert "sk_live_never_echo_me" not in repr(payload)
