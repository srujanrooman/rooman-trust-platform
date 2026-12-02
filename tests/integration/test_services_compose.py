"""Needs the compose stack: set TRUST_TEST_SERVICES=1 (`make up` first)."""

import os
import uuid

import pytest

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("TRUST_TEST_SERVICES") != "1",
        reason="compose stack not requested",
    ),
]


def test_rabbitmq_roundtrip_via_worker_topology() -> None:
    from trust.workers.runner import roundtrip_check

    assert roundtrip_check() is True


def test_minio_put_get_delete_roundtrip() -> None:
    from trust.shared.storage import ObjectStore, tenant_key

    store = ObjectStore()
    store.ensure_bucket(store.quarantine)
    key = tenant_key(uuid.uuid4(), "bootstrap-object")
    payload = b"rooman-trust bootstrap " + uuid.uuid4().bytes
    store.put(store.quarantine, key, payload)
    assert store.get(store.quarantine, key) == payload
    store.delete(store.quarantine, key)
