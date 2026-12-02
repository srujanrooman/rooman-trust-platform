import uuid

import pytest

from trust.platform.authorization.policy import (
    Principal,
    ResourceContext,
    authorize,
    can_grant,
)
from trust.platform.identity.passwords import (
    hash_password,
    validate_password_policy,
    verify_password,
)
from trust.shared.errors import Forbidden, ValidationFailed

TENANT = uuid.uuid4()


def _p(perms: set[str], kind: str = "human", user_kind: str = "internal", vendor=None) -> Principal:  # type: ignore[no-untyped-def]
    return Principal(
        user_id=uuid.uuid4(),
        tenant_id=TENANT,
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind=kind,
        user_kind=user_kind,
        vendor_id=vendor,
        permissions=frozenset(perms),
        is_platform_admin=False,
        correlation_id="cid",
    )


def test_denies_by_default() -> None:
    with pytest.raises(Forbidden):
        authorize(_p(set()), "contract.read")


def test_allows_held_permission() -> None:
    authorize(_p({"contract.read"}), "contract.read")


@pytest.mark.parametrize("kind", ["service", "ai"])
def test_human_only_permissions_refuse_non_humans(kind: str) -> None:
    with pytest.raises(Forbidden):
        authorize(_p({"contract.approve"}, kind=kind), "contract.approve")


def test_resource_in_other_tenant_denied() -> None:
    with pytest.raises(Forbidden):
        authorize(_p({"contract.read"}), "contract.read", ResourceContext(uuid.uuid4()))


def test_external_user_limited_to_own_vendor() -> None:
    mine, other = uuid.uuid4(), uuid.uuid4()
    p = _p({"vendor.document.upload"}, user_kind="external", vendor=mine)
    authorize(p, "vendor.document.upload", ResourceContext(TENANT, mine))
    with pytest.raises(Forbidden):
        authorize(p, "vendor.document.upload", ResourceContext(TENANT, other))


def test_cannot_grant_beyond_own_permissions() -> None:
    assert can_grant(frozenset({"a", "b"}), frozenset({"a"}))
    assert not can_grant(frozenset({"a"}), frozenset({"a", "b"}))


def test_password_hash_is_argon2id_and_verifies() -> None:
    h = hash_password("a-long-enough-passphrase")
    assert h.startswith("$argon2id$")
    assert verify_password(h, "a-long-enough-passphrase")
    assert not verify_password(h, "wrong")
    assert not verify_password("not-a-hash", "x")


def test_password_policy() -> None:
    with pytest.raises(ValidationFailed):
        validate_password_policy("short", "a@b.co", 12)
    validate_password_policy("a-long-enough-passphrase", "a@b.co", 12)


def test_vendor_approval_is_human_only() -> None:
    with pytest.raises(Forbidden):
        authorize(_p({"vendor.approve"}, kind="ai"), "vendor.approve")
