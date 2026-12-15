"""Unit tests for the Redis-backed rate limiter (trust.shared.rate_limit)."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from trust.shared.errors import RateLimited
from trust.shared.rate_limit import (
    RateLimitExceeded,
    RateLimitResult,
    RedisRateLimiter,
    enforce_api_key_rate_limit,
    get_rate_limiter,
)


class FakeRedis:
    """In-memory fake Redis sorted-set client for testing."""

    def __init__(self) -> None:
        self._data: dict[str, dict[float, str]] = {}
        self._should_fail = False

    def ping(self) -> None:
        if self._should_fail:
            raise ConnectionError("redis down")

    def pipeline(self) -> FakePipeline:
        return FakePipeline(self)

    def zrange(self, key: str, start: int, stop: int, withscores: bool = False) -> Any:
        entries = self._data.get(key, {})
        if not entries:
            return []
        sorted_items = sorted(entries.items(), key=lambda x: x[0])
        result = [(k, v) for k, v in sorted_items[start : stop + 1]]
        if withscores:
            return [(member, score) for score, member in result]
        return [member for _, member in result]

    def close(self) -> None:
        pass


class FakePipeline:
    def __init__(self, redis: FakeRedis) -> None:
        self._redis = redis

    def zadd(self, key: str, mapping: dict[str, float]) -> None:
        if self._redis._should_fail:
            raise ConnectionError("redis down")
        data = self._redis._data.setdefault(key, {})
        for member, score in mapping.items():
            data[score] = member

    def zremrangebyscore(self, key: str, min_score: float, max_score: float) -> None:
        data = self._redis._data.get(key)
        if data is None:
            return
        to_remove = [s for s in data if min_score <= s <= max_score]
        for s in to_remove:
            del data[s]

    def zcard(self, key: str) -> int:
        return len(self._redis._data.get(key, {}))

    def expire(self, key: str, seconds: int) -> None:
        pass

    def execute(self) -> list[Any]:
        last_key = list(self._redis._data.keys())[-1] if self._redis._data else ""
        return [None, None, len(self._redis._data.get(last_key, {})), None]


class FakeSettings:
    def __init__(
        self,
        *,
        rate_limit_enabled: bool = True,
        redis_url: str | None = "redis://localhost:6379/0",
        rate_limit_requests: int = 5,
        rate_limit_window_seconds: int = 60,
    ) -> None:
        self.rate_limit_enabled = rate_limit_enabled
        self.redis_url = redis_url
        self.rate_limit_requests = rate_limit_requests
        self.rate_limit_window_seconds = rate_limit_window_seconds


class FailingLimiter:
    def check(self, tenant_id: str, key_id: str) -> RateLimitResult:
        raise ConnectionError("redis down")


@pytest.fixture
def fake_redis() -> FakeRedis:
    return FakeRedis()


@pytest.fixture
def limiter(fake_redis: FakeRedis) -> RedisRateLimiter:
    return RedisRateLimiter(fake_redis, limit=5, window_seconds=60)


def test_rate_limit_result_defaults() -> None:
    r = RateLimitResult(allowed=True)
    assert r.allowed is True
    assert r.retry_after is None


def test_limiter_allows_under_limit(limiter: RedisRateLimiter) -> None:
    for _ in range(5):
        result = limiter.check("tenant-1", "key-1")
        assert result.allowed is True


def test_limiter_rejects_over_limit(limiter: RedisRateLimiter) -> None:
    for _ in range(5):
        limiter.check("tenant-1", "key-1")
    result = limiter.check("tenant-1", "key-1")
    assert result.allowed is False
    assert result.retry_after is not None
    assert result.retry_after >= 0


def test_limiter_tenant_isolation(limiter: RedisRateLimiter) -> None:
    for _ in range(5):
        limiter.check("tenant-a", "key-1")
    result = limiter.check("tenant-b", "key-1")
    assert result.allowed is True


def test_limiter_key_isolation(limiter: RedisRateLimiter) -> None:
    for _ in range(5):
        limiter.check("tenant-1", "key-a")
    result = limiter.check("tenant-1", "key-b")
    assert result.allowed is True


def test_limiter_redis_down_raises(fake_redis: FakeRedis) -> None:
    fake_redis._should_fail = True
    limiter = RedisRateLimiter(fake_redis, limit=5, window_seconds=60)
    with pytest.raises(ConnectionError):
        limiter.check("tenant-1", "key-1")


def test_enforce_api_key_rate_limit_allows() -> None:
    settings = FakeSettings(rate_limit_enabled=False)
    enforce_api_key_rate_limit(settings, "tenant-1", "key-1")


def test_enforce_api_key_rate_limit_rejects_over_limit(fake_redis: FakeRedis) -> None:
    settings = FakeSettings(rate_limit_enabled=True, redis_url="redis://localhost:6379/0")
    limiter = RedisRateLimiter(fake_redis, limit=2, window_seconds=60)

    with (
        patch("trust.shared.rate_limit.get_rate_limiter", return_value=limiter),
        pytest.raises(RateLimited) as exc_info,
    ):
        enforce_api_key_rate_limit(settings, "tenant-1", "key-1")
        enforce_api_key_rate_limit(settings, "tenant-1", "key-1")
        enforce_api_key_rate_limit(settings, "tenant-1", "key-1")
    assert exc_info.value.status == 429
    assert exc_info.value.retry_after is not None


def test_enforce_api_key_rate_limit_redis_down_fail_closed() -> None:
    settings = FakeSettings(rate_limit_enabled=True, redis_url="redis://localhost:6379/0")

    with (
        patch("trust.shared.rate_limit.get_rate_limiter", return_value=FailingLimiter()),
        pytest.raises(RateLimitExceeded),
    ):
        enforce_api_key_rate_limit(settings, "tenant-1", "key-1")


def test_get_rate_limiter_disabled() -> None:
    settings = FakeSettings(rate_limit_enabled=False)
    assert get_rate_limiter(settings) is None


def test_get_rate_limiter_no_redis_url() -> None:
    settings = FakeSettings(rate_limit_enabled=True, redis_url=None)
    assert get_rate_limiter(settings) is None


def test_rate_limited_has_retry_after() -> None:
    exc = RateLimited(detail="too many", retry_after=30.5)
    assert exc.status == 429
    assert exc.code == "RATE_LIMITED"
    assert exc.retry_after == 30.5
    assert exc.extra["retry_after"] == 30.5


def test_rate_limited_without_retry_after() -> None:
    exc = RateLimited(detail="too many")
    assert exc.retry_after is None
    assert "retry_after" not in exc.extra


def test_rate_limit_exceeded() -> None:
    exc = RateLimitExceeded()
    assert str(exc) == "rate limit exceeded"
    exc2 = RateLimitExceeded(retry_after=10.0)
    assert exc2.retry_after == 10.0
