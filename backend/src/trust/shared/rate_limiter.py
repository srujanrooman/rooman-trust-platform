"""Redis-backed per-tenant API rate limiter.

Uses Redis INCR with TTL to track request counts per tenant + API key.
Designed as a FastAPI dependency for per-endpoint or per-router rate limiting.

Typical usage in router.py:
    from trust.shared.rate_limiter import rate_limit_dependency
    @router.get("/items", dependencies=[Depends(rate_limit_dependency)])

Or globally in app.py:
    from trust.shared.rate_limiter import RateLimiter, rate_limit_dependency
    limiter = RateLimiter(redis_client, default_limit=200, default_ttl=60)
"""

from __future__ import annotations

import importlib
import time
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from trust.shared.errors import RateLimited

if TYPE_CHECKING:
    from fastapi import Request

try:
    redis: Any = importlib.import_module("redis")
except ImportError:  # pragma: no cover - optional dependency
    redis = None


class RateLimitExceeded(RateLimited):
    """Raised when the rate limit is exceeded."""

    def __init__(
        self,
        message: str = "Rate limit exceeded",
        retry_after: int | None = None,
    ):
        self.message = message
        self.retry_after = retry_after
        super().__init__(detail=message, retry_after=retry_after)


class RateLimiter:
    """Counter-based rate limiter backed by Redis.

    Keys are formatted as: "{key_prefix}:{tenant_id}:{identifier}"
    where identifier is typically an API key or user ID.

    Uses a Redis Lua script for atomic INCR + EXPIRE.

    Parameters
    ----------
    redis_client : redis.Redis
        Connected Redis client.
    default_limit : int
        Maximum requests per window.
    default_ttl : int
        Time-to-live in seconds for the counter key.
    """

    def __init__(
        self,
        redis_client: Any,
        default_limit: int = 100,
        default_ttl: int = 60,
    ) -> None:
        if redis_client is None and redis is None:
            raise ImportError("redis package is required")
        self.redis = redis_client
        self.default_limit = default_limit
        self.default_ttl = default_ttl

    def _key(self, tenant_id: str, identifier: str, key_prefix: str = "rate_limit") -> str:
        """Build the Redis key for this tenant/identifier combo."""
        return f"{key_prefix}:{tenant_id}:{identifier}"

    def check_sync(
        self,
        tenant_id: str,
        identifier: str,
        *,
        limit: int | None = None,
        ttl: int | None = None,
        fail_closed: bool = False,
    ) -> tuple[bool, int | None]:
        """Synchronously check rate limit using atomic Redis Lua INCR + EXPIRE.

        If Redis is unavailable the default is to fail open (allow). Security-sensitive
        callers pass ``fail_closed=True`` so an outage rejects instead of bypassing the limit.
        """
        limit = limit or self.default_limit
        ttl = ttl or self.default_ttl
        key = self._key(tenant_id, identifier)

        lua = """
        local key = KEYS[1]
        local limit = tonumber(ARGV[1])
        local ttl = tonumber(ARGV[2])
        local now = tonumber(ARGV[3])

        local current = redis.call("INCR", key)
        if current == 1 then
            redis.call("EXPIRE", key, ttl)
        end

        local allowed = current <= limit
        local retry = allowed and 0 or ttl
        return allowed and current or -current, retry
        """

        try:
            current, retry = self.redis.eval(lua, 1, key, limit, ttl, int(time.time()))
            if isinstance(current, int) and current > 0:
                return True, None
            return False, int(retry) if retry else ttl
        except Exception:
            if fail_closed:
                return False, ttl
            # Fail-open: allow the request if Redis is unavailable
            return True, None

    async def check(
        self,
        tenant_id: str,
        identifier: str,
        *,
        limit: int | None = None,
        ttl: int | None = None,
    ) -> tuple[bool, int | None]:
        """Check rate limit.

        Returns ``(allowed, retry_after)``.
        - ``allowed`` is True if the request counts against the limit.
        - ``retry_after`` is set when rate limited (seconds to wait).
        """
        return self.check_sync(tenant_id, identifier, limit=limit, ttl=ttl)

    async def optional(
        self,
        fn: Callable[[], Awaitable[Any]],
        tenant_id: str,
        identifier: str,
        *,
        limit: int | None = None,
        ttl: int | None = None,
    ) -> Any:
        """Run ``fn`` if rate limit allows, otherwise raise RateLimitExceeded."""
        allowed, retry_after = await self.check(tenant_id, identifier, limit=limit, ttl=ttl)
        if allowed:
            return await fn()
        raise RateLimitExceeded(message="Rate limit exceeded", retry_after=retry_after)


def build_redis_limiter(
    redis_url: str | None,
    *,
    default_limit: int = 200,
    default_ttl: int = 60,
) -> RateLimiter | None:
    """Create a RateLimiter if redis_url is configured and redis is installed."""
    if not redis_url or redis is None:
        return None
    client = redis.Redis.from_url(
        redis_url,
        socket_connect_timeout=1.0,
        socket_timeout=1.0,
        decode_responses=False,
    )
    return RateLimiter(client, default_limit=default_limit, default_ttl=default_ttl)


def rate_limit_dependency(
    limiter: RateLimiter,
    tenant_id: str,
    identifier: str,
    *,
    limit: int | None = None,
    ttl: int | None = None,
) -> Callable[[Request], Awaitable[None]]:
    """FastAPI dependency that applies rate limiting.

    Usage in routes:
        @router.get("/items")
        async def list_items(
            request: Request,
            _: dict = Depends(rate_limit_dependency(limiter, tenant_id="...", identifier="..."))
        )

    Or with a wrapper that extracts tenant/identifier from request headers.
    """

    async def dependency(
        request: Request,
    ) -> None:
        # Extract tenant and identifier from request
        # Headers: X-Tenant-Id, X-API-Key
        tid = request.headers.get("X-Tenant-Id", "") if hasattr(request, "headers") else ""
        ident = request.headers.get("X-API-Key", "") if hasattr(request, "headers") else ""

        if not tid or not ident:
            # If no headers, skip limiting (or could fail-closed)
            return

        allowed, retry_after = await limiter.check(tid, ident, limit=limit, ttl=ttl)
        if not allowed:
            raise RateLimitExceeded(
                message="Rate limit exceeded",
                retry_after=retry_after,
            )

    return dependency
