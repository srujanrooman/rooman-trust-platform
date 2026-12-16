"""Unit tests for MinIO backup/restore, Redis rate-limiter wiring, and worker metrics."""

from __future__ import annotations

import concurrent.futures
import io
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from trust.api.app import create_app
from trust.platform.authorization.policy import Principal
from trust.shared.rate_limiter import RateLimiter
from trust.workers.metrics import WorkerMetrics, start_metrics_server

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.minio_backup import backup_buckets, restore_backup  # noqa: E402


class _MemS3:
    def __init__(self) -> None:
        self.buckets: dict[str, dict[str, dict[str, object]]] = {
            "trust-quarantine": {
                "doc1.pdf": {
                    "Body": b"%PDF-1.4 sample1",
                    "ETag": '"etag-1"',
                    "ContentType": "application/pdf",
                    "Metadata": {"tenant": "t1"},
                    "LastModified": datetime.now(UTC),
                }
            },
            "trust-released": {
                "doc2.pdf": {
                    "Body": b"%PDF-1.4 sample2",
                    "ETag": '"etag-2"',
                    "ContentType": "application/pdf",
                    "Metadata": {"tenant": "t1"},
                    "LastModified": datetime.now(UTC),
                }
            },
        }

    def head_bucket(self, Bucket: str) -> None:
        if Bucket not in self.buckets:
            raise KeyError(Bucket)

    def create_bucket(self, Bucket: str) -> None:
        self.buckets.setdefault(Bucket, {})

    def get_paginator(self, _name: str):
        parent = self

        class _Pag:
            def paginate(self, Bucket: str):
                contents = [
                    {
                        "Key": k,
                        "ETag": v["ETag"],
                        "Size": len(v["Body"]),  # type: ignore[arg-type]
                        "LastModified": v["LastModified"],
                    }
                    for k, v in parent.buckets.get(Bucket, {}).items()
                ]
                return [{"Contents": contents}]

        return _Pag()

    def get_object(self, Bucket: str, Key: str) -> dict[str, object]:
        obj = self.buckets[Bucket][Key]
        return {
            "Body": io.BytesIO(obj["Body"]),  # type: ignore[arg-type]
            "ContentType": obj["ContentType"],
            "Metadata": obj["Metadata"],
        }

    def put_object(
        self, Bucket: str, Key: str, Body: bytes, ContentType: str, Metadata: dict
    ) -> None:
        self.buckets.setdefault(Bucket, {})[Key] = {
            "Body": Body,
            "ETag": f'"{len(Body)}"',
            "ContentType": ContentType,
            "Metadata": Metadata,
            "LastModified": datetime.now(UTC),
        }


def test_minio_encrypted_incremental_backup_and_isolated_restore(tmp_path: Path) -> None:
    s3 = _MemS3()
    b1 = backup_buckets(
        s3_client=s3,
        buckets=["trust-quarantine", "trust-released"],
        backup_root=tmp_path,
        passphrase="test-passphrase-2026",
    )
    assert b1["total_objects"] == 2
    assert b1["downloaded"] == 2
    assert b1["encrypted"] is True

    b2 = backup_buckets(
        s3_client=s3,
        buckets=["trust-quarantine", "trust-released"],
        backup_root=tmp_path,
        passphrase="test-passphrase-2026",
    )
    assert b2["downloaded"] == 0
    assert b2["reused_incremental"] == 2

    res = restore_backup(
        s3_client=s3,
        archive_path=Path(b2["archive"]),
        target_prefix="dr-verify-",
        passphrase="test-passphrase-2026",
    )
    assert res == {"restored": 2, "verified": 2, "buckets": 2}
    assert "dr-verify-trust-quarantine" in s3.buckets


class _AtomicFakeRedis:
    def __init__(self, *, fail: bool = False) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = {}
        self.fail = fail

    def eval(
        self, _lua: str, _nkeys: int, key: str, limit: int, ttl: int, _now: int
    ) -> tuple[int, int]:
        if self.fail:
            raise ConnectionError("redis down")
        with self._lock:
            cur = self._counts.get(key, 0) + 1
            self._counts[key] = cur
            if cur <= int(limit):
                return (cur, 0)
            return (-cur, int(ttl))


def test_rate_limiter_concurrency_and_fail_open() -> None:
    limiter = RateLimiter(_AtomicFakeRedis(), default_limit=5, default_ttl=45)
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as ex:
        results = list(ex.map(lambda _: limiter.check_sync("t1", "u1"), range(12)))
    allowed = sum(1 for ok, _ in results if ok)
    blocked = [retry for ok, retry in results if not ok]
    assert allowed == 5
    assert len(blocked) == 7
    assert all(r == 45 for r in blocked)

    # Outage fail-open behavior
    outage_limiter = RateLimiter(_AtomicFakeRedis(fail=True), default_limit=1, default_ttl=60)
    assert outage_limiter.check_sync("t1", "u1") == (True, None)


def test_app_enforces_429_and_retry_after_on_auth_and_authenticated_routes(monkeypatch) -> None:
    import uuid

    from fastapi import Depends

    from trust.platform.identity import auth as auth_mod

    app = create_app()

    @app.get("/_test/rl-auth")
    def _rl_auth(p: Principal = Depends(auth_mod.get_principal)) -> dict[str, str]:
        return {"tenant_id": str(p.tenant_id), "user_id": str(p.user_id)}

    fake_redis = _AtomicFakeRedis()
    app.state.rate_limiter = RateLimiter(fake_redis, default_limit=2, default_ttl=30)
    client = TestClient(app)

    # 1. Auth abuse-path limit (30/min): exhaust via fake_redis pre-seeding
    fake_redis._counts["rate_limit:auth:testclient:/api/v1/auth/login"] = 30
    r429 = client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": "wrong"})
    assert r429.status_code == 429
    assert r429.headers.get("Retry-After") == "60"

    # 2. Authenticated route derives tenant/user from verified Principal, ignores X-Tenant-Id
    p = Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"audit.read"}),
        is_platform_admin=False,
        correlation_id="corr",
    )
    monkeypatch.setattr(auth_mod, "authenticate_bearer_token", lambda *_args: p)
    headers = {"Authorization": "Bearer fake-jwt", "X-Tenant-Id": "spoofed-tenant"}
    assert client.get("/_test/rl-auth", headers=headers).status_code == 200
    assert client.get("/_test/rl-auth", headers=headers).status_code == 200
    third = client.get("/_test/rl-auth", headers=headers)
    assert third.status_code == 429
    assert third.headers.get("Retry-After") == "30"
    assert f"rate_limit:{p.tenant_id}:{p.user_id}" in fake_redis._counts
    assert "rate_limit:spoofed-tenant:u" not in fake_redis._counts


def test_worker_metrics_http_server() -> None:
    reg = WorkerMetrics()
    reg.set_queue_depths({"trust.contracts": 3, "trust.contracts.dlq": 0}, rabbitmq_up=True)
    reg.set_outbox_stats(pending=4, stuck=1)
    reg.record_job("trust.contracts", success=True, duration_s=0.125)
    reg.record_job("trust.contracts", success=False, duration_s=0.5, retried=True)

    srv = start_metrics_server(reg, host="127.0.0.1", port=0)
    try:
        port = srv.server_address[1]
        resp = httpx.get(f"http://127.0.0.1:{port}/metrics", timeout=3.0, trust_env=False)
        assert resp.status_code == 200
        text = resp.text
        assert "trust_worker_up 1" in text
        assert "trust_worker_rabbitmq_up 1" in text
        assert 'trust_worker_queue_depth{queue="trust.contracts"} 3' in text
        assert "trust_worker_outbox_stuck 1" in text
        assert 'trust_worker_jobs_completed_total{queue="trust.contracts"} 1' in text
        assert 'trust_worker_jobs_failed_total{queue="trust.contracts"} 1' in text
        assert 'trust_worker_jobs_retried_total{queue="trust.contracts"} 1' in text
    finally:
        srv.shutdown()
        srv.server_close()


def test_rate_limiter_outage_fails_closed_when_requested() -> None:
    limiter = RateLimiter(_AtomicFakeRedis(fail=True), default_limit=1, default_ttl=60)
    assert limiter.check_sync("t1", "u1", fail_closed=True) == (False, 60)
    # Default stays fail-open for non-sensitive callers.
    assert limiter.check_sync("t1", "u1") == (True, None)


class _StubLimiter:
    """Records calls so the middleware's pre-authentication throttling is observable."""

    def __init__(self, *, allow: bool) -> None:
        self.allow = allow
        self.calls: list[tuple[str, str, bool]] = []

    def check_sync(self, scope, ident, *, limit=None, ttl=None, fail_closed=False):  # type: ignore[no-untyped-def]
        self.calls.append((scope, ident, fail_closed))
        return (self.allow, None if self.allow else 60)


def test_api_key_routes_are_throttled_per_ip_before_authentication() -> None:
    from fastapi.testclient import TestClient

    from trust.api.app import create_app
    from trust.shared.settings import Settings

    app = create_app(Settings(_env_file=None))
    stub = _StubLimiter(allow=False)
    app.state.rate_limiter = stub
    client = TestClient(app)

    # No valid key at all: the request must be rejected by the IP bucket, not by authentication.
    r = client.get("/api/v1/integrations/forms", headers={"X-API-Key": "rtk_bogus"})
    assert r.status_code == 429
    assert r.headers["Retry-After"] == "60"
    assert stub.calls and stub.calls[0][0] == "apikey-ip"

    # With capacity available the request proceeds to authentication (401, not 429).
    stub.allow = True
    r = client.get("/api/v1/integrations/forms", headers={"X-API-Key": "rtk_bogus"})
    assert r.status_code == 401
