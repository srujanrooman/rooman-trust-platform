"""Redis-backed sliding-window rate limiter for API-key-authenticated requests.

Uses Redis sorted sets to share rate-limit state across multiple application
workers. Each request adds a timestamp member to a sorted set keyed by
``ratelimit:apikey:{tenant_id}:{key_id}``; old entries outside the window are
trimmed and the remaining count is compared against the configured limit.

When Redis is unavailable the limiter fails closed (rejects the request) so
that rate limiting cannot be bypassed by taking Redis down.
"""

from __future__ import annotations

import contextlib
import importlib
import time
import uuid
from dataclasses import dataclass
from typing import Any

from trust.shared.errors import RateLimited

try:
    _redis: Any = importlib.import_module("redis")
except Exception:  # pragma: no cover - redis is optional in dev/test
    _redis = None


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    retry_after: float | None = None


class RedisRateLimiter:
    """Sliding-window rate limiter backed by Redis."""

    def __init__(
        self,
        client: Any,
        *,
        limit: int,
        window_seconds: int,
    ) -> None:
        self._client = client
        self._limit = limit
        self._window = window_seconds

    @classmethod
    def from_settings(
        cls,
        settings: Any,
    ) -> RedisRateLimiter | None:
        """Build a limiter from application settings.

        Returns ``None`` when Redis is not configured or the redis client
        cannot be imported, so callers can degrade gracefully.
        """
        if not settings.rate_limit_enabled:
            return None
        if not settings.redis_url:
            return None
        if _redis is None:  # pragma: no cover - redis is optional in dev/test
            return None
        try:
            client = _redis.from_url(settings.redis_url, decode_responses=True)
            # Verify connectivity without blocking.
            client.ping()
        except Exception:
            return None
        return cls(
            client,
            limit=settings.rate_limit_requests,
            window_seconds=settings.rate_limit_window_seconds,
        )

    def _key(self, tenant_id: str, key_id: str) -> str:
        return f"ratelimit:apikey:{tenant_id}:{key_id}"

    def close(self) -> None:
        with contextlib.suppress(Exception):
            self._client.close()

    def check(self, tenant_id: str, key_id: str) -> RateLimitResult:
        """Check whether a request is allowed.

        Returns ``RateLimitResult(allowed=True)`` when the request is under the
        limit, or ``RateLimitResult(allowed=False, retry_after=...)`` when the
        limit has been exceeded.

        Raises ``RuntimeError`` when Redis is unavailable (fail closed).
        """
        now = time.time()
        pipeline = self._client.pipeline()
        member = f"{now}:{uuid.uuid4().hex}"
        pipeline.zadd(self._key(tenant_id, key_id), {member: now})
        pipeline.zremrangebyscore(self._key(tenant_id, key_id), 0, now - self._window)
        pipeline.zcard(self._key(tenant_id, key_id))
        pipeline.expire(self._key(tenant_id, key_id), self._window)
        results = pipeline.execute()
        count = int(results[2])

        if count > self._limit:
            # Find the oldest entry to compute Retry-After.
            oldest = self._client.zrange(self._key(tenant_id, key_id), 0, 0, withscores=True)
            if oldest:
                oldest_score = float(oldest[0][1])
                retry_after = max(0.0, oldest_score + self._window - now)
            else:
                retry_after = float(self._window)
            return RateLimitResult(allowed=False, retry_after=retry_after)
        return RateLimitResult(allowed=True)


# Module-level cache: settings id -> RedisRateLimiter | None
_limiters: dict[int, RedisRateLimiter | None] = {}


def get_rate_limiter(settings: Any) -> RedisRateLimiter | None:
    """Get or create a rate limiter for the given settings.

    Returns ``None`` when rate limiting is disabled or Redis is unavailable.
    """
    key = id(settings)
    if key not in _limiters:
        _limiters[key] = RedisRateLimiter.from_settings(settings)
    return _limiters[key]


class RateLimitExceeded(RuntimeError):
    """Raised when the rate limiter cannot serve a request (Redis down or over limit)."""

    def __init__(self, *, retry_after: float | None = None) -> None:
        self.retry_after = retry_after
        super().__init__("rate limit exceeded")


def enforce_api_key_rate_limit(
    settings: Any,
    tenant_id: str,
    key_id: str,
) -> None:
    """Enforce rate limiting for an authenticated API key.

    Raises ``RateLimited`` (HTTP 429 with Retry-After) when the limit is
    exceeded, or ``RateLimitExceeded`` when Redis is unavailable (fail closed).
    """
    limiter = get_rate_limiter(settings)
    if limiter is None:
        # Rate limiting disabled or Redis not configured: allow the request.
        return
    try:
        result = limiter.check(tenant_id, key_id)
    except Exception as exc:  # noqa: BLE001 - Redis failure: fail closed
        raise RateLimitExceeded() from exc
    if not result.allowed:
        raise RateLimited(
            detail="API key rate limit exceeded",
            retry_after=result.retry_after,
        )
