import uuid

import pytest

from trust.shared.storage import tenant_key


def test_keys_are_tenant_prefixed() -> None:
    t = uuid.uuid4()
    assert tenant_key(t, "doc-1") == f"{t}/doc-1"


@pytest.mark.parametrize("bad", ["../other", "a/b", ".."])
def test_path_traversal_ids_rejected(bad: str) -> None:
    with pytest.raises(ValueError):
        tenant_key(uuid.uuid4(), bad)
