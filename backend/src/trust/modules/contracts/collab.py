"""Real-time contract co-authoring: authorization policy and a multi-worker broadcast hub.

Authorization (``authorize_collab``)
    * Connecting requires a valid session, ``contract.read`` and tenant-scoped access to the
      contract (row-level security + ``scope_contract``). External/vendor principals are refused
      outright: the socket carries unsaved internal draft text.
    * Sending a ``draft_sync`` additionally requires ``contract.edit`` and an editable contract
      status. Permissions are reloaded from the database for *every* draft message, so a role
      revoked mid-session stops taking effect immediately.

Broadcast (``CollabHub``)
    * Single process (no ``TRUST_REDIS_URL``): rooms are held in memory.
    * Multiple workers: events fan out through Redis pub/sub (``trust:collab:evt:<room>``) and
      presence lives in a Redis hash with a TTL, so every worker sees every collaborator.
      If Redis is unavailable the hub degrades to local-only delivery instead of failing the
      editing session.

Rich HTML is *not* sanitized here: the router passes it through
``documents.sanitize_rich_html`` (the single trusted policy) before it reaches ``publish``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from trust.modules.contracts import service
from trust.modules.contracts._common import InvalidTransition, check_perm, is_external
from trust.modules.contracts.catalogue import EDITABLE_STATUSES
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import authenticate_bearer_token
from trust.shared.errors import Forbidden

log = logging.getLogger("trust.contracts.collab")

CHANNEL_PREFIX = "trust:collab:evt:"
PRESENCE_PREFIX = "trust:collab:presence:"
PRESENCE_TTL_SECONDS = 600
SEND_TIMEOUT_SECONDS = 5.0
SUBSCRIBE_TIMEOUT_SECONDS = 2.0
COLLAB_EDITABLE_STATUSES = EDITABLE_STATUSES | {"renewing"}


def authorize_collab(
    ctx: Any, token: str, contract_id: uuid.UUID, *, require_edit: bool
) -> Principal:
    """Authenticate ``token`` and authorize collaboration on ``contract_id`` (blocking I/O).

    Raises the platform errors (``Unauthenticated``/``SessionInvalid``/``Forbidden``/``NotFound``
    /``InvalidTransition``); callers map them to WebSocket close codes.
    """
    p = authenticate_bearer_token(ctx, token, f"ws-{contract_id}")
    if is_external(p):
        raise Forbidden("external users cannot join live co-authoring")
    contract = service.get_contract(ctx, p, contract_id)  # contract.read + tenant/RLS scope
    if require_edit:
        check_perm(ctx, p, "contract.edit")
        if contract.get("status") not in COLLAB_EDITABLE_STATUSES:
            raise InvalidTransition("contract is not editable", code="CONTRACT_NOT_EDITABLE")
    return p


@dataclass(eq=False)
class CollabConn:
    ws: WebSocket
    user_id: str
    conn_id: str = field(default_factory=lambda: uuid.uuid4().hex)


class CollabHub:
    """Room registry with optional Redis pub/sub fan-out across worker processes."""

    def __init__(self, redis_client: Any | None = None) -> None:
        self._redis = redis_client
        self._rooms: dict[str, dict[str, CollabConn]] = {}
        self._subscriber: asyncio.Task[None] | None = None
        self._pubsub: Any | None = None
        self._lock = asyncio.Lock()
        self._subscribed = asyncio.Event()
        self._degraded = False  # True while redis is unreachable: skip waiting on the subscription

    # ------------------------------------------------------------------ membership

    async def join(self, room: str, conn: CollabConn) -> None:
        self._rooms.setdefault(room, {})[conn.conn_id] = conn
        await self._ensure_subscriber()
        if self._redis is not None:
            try:
                key = PRESENCE_PREFIX + room
                await self._redis.hset(key, conn.conn_id, conn.user_id)
                await self._redis.expire(key, PRESENCE_TTL_SECONDS)
            except Exception:  # noqa: BLE001 - presence is best effort
                log.warning("collab presence join failed", exc_info=True)
        await self.publish(
            room, {"type": "presence", "active_users": await self.active_users(room)}
        )

    async def leave(self, room: str, conn: CollabConn) -> None:
        members = self._rooms.get(room)
        if members is not None:
            members.pop(conn.conn_id, None)
            if not members:
                self._rooms.pop(room, None)
        if self._redis is not None:
            try:
                await self._redis.hdel(PRESENCE_PREFIX + room, conn.conn_id)
            except Exception:  # noqa: BLE001
                log.warning("collab presence leave failed", exc_info=True)
        await self.publish(
            room, {"type": "presence", "active_users": await self.active_users(room)}
        )

    async def active_users(self, room: str) -> list[str]:
        if self._redis is not None:
            try:
                values = await self._redis.hvals(PRESENCE_PREFIX + room)
                return sorted(str(v) for v in values)
            except Exception:  # noqa: BLE001 - fall back to this worker's view
                log.warning("collab presence read failed", exc_info=True)
        return sorted(c.user_id for c in self._rooms.get(room, {}).values())

    # ------------------------------------------------------------------ broadcast

    async def publish(
        self, room: str, payload: dict[str, Any], *, origin: CollabConn | None = None
    ) -> None:
        """Deliver ``payload`` to every connection in ``room`` on every worker, except ``origin``."""
        skip = origin.conn_id if origin is not None else None
        if self._redis is not None:
            try:
                await self._redis.publish(
                    CHANNEL_PREFIX + room,
                    json.dumps({"payload": payload, "skip": skip}, separators=(",", ":")),
                )
                return
            except Exception:  # noqa: BLE001 - degrade to local delivery
                log.warning("collab redis publish failed; delivering locally", exc_info=True)
        await self._deliver_local(room, payload, skip)

    async def _deliver_local(self, room: str, payload: dict[str, Any], skip: str | None) -> None:
        for conn in list(self._rooms.get(room, {}).values()):
            if conn.conn_id == skip:
                continue
            try:
                await asyncio.wait_for(conn.ws.send_json(payload), SEND_TIMEOUT_SECONDS)
            except Exception:  # noqa: BLE001 - drop slow/stale peers, never break the sender
                log.debug("collab peer send failed", exc_info=True)

    # ------------------------------------------------------------------ redis subscriber

    async def _ensure_subscriber(self) -> None:
        if self._redis is None:
            return
        async with self._lock:
            if self._subscriber is None or self._subscriber.done():
                self._subscribed.clear()
                self._subscriber = asyncio.create_task(self._run_subscriber())
        # Pub/sub has no replay: wait until the subscription is live so this worker does not miss
        # (or fail to receive its own) first presence event. On timeout we degrade, not fail.
        if self._degraded:
            return
        try:
            await asyncio.wait_for(self._subscribed.wait(), SUBSCRIBE_TIMEOUT_SECONDS)
        except TimeoutError:
            self._degraded = True

    async def _run_subscriber(self) -> None:
        backoff = 0.5
        while True:
            assert self._redis is not None
            try:
                pubsub = self._redis.pubsub()
                self._pubsub = pubsub
                await pubsub.psubscribe(CHANNEL_PREFIX + "*")
                self._subscribed.set()
                self._degraded = False
                backoff = 0.5
                while True:
                    msg = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if msg is None:
                        continue
                    await self._handle_redis_message(msg)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - reconnect with capped backoff
                self._subscribed.clear()
                self._degraded = True
                log.warning("collab subscriber error; reconnecting", exc_info=True)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 10.0)

    async def _handle_redis_message(self, msg: dict[str, Any]) -> None:
        try:
            channel = msg["channel"]
            channel = channel.decode() if isinstance(channel, bytes) else str(channel)
            room = channel.removeprefix(CHANNEL_PREFIX)
            data = msg["data"]
            event = json.loads(data.decode() if isinstance(data, bytes) else data)
            payload = event["payload"]
            if not isinstance(payload, dict):
                return
        except Exception:  # noqa: BLE001 - ignore foreign/garbled frames
            log.debug("collab ignored malformed redis frame", exc_info=True)
            return
        await self._deliver_local(room, payload, event.get("skip"))

    async def close(self) -> None:
        if self._subscriber is not None:
            self._subscriber.cancel()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await self._subscriber
            self._subscriber = None
        if self._pubsub is not None:
            with contextlib.suppress(Exception):
                await self._pubsub.aclose()
            self._pubsub = None
        if self._redis is not None:
            with contextlib.suppress(Exception):
                await self._redis.aclose()
        self._rooms.clear()


def build_collab_hub(redis_url: str | None) -> CollabHub:
    """Create the hub; Redis-backed when ``redis_url`` is set and the client is installed."""
    if not redis_url:
        return CollabHub()
    try:
        from redis import asyncio as redis_asyncio  # type: ignore[import-untyped]  # noqa: PLC0415 - optional dependency

        return CollabHub(redis_asyncio.from_url(redis_url, decode_responses=True))
    except Exception:  # noqa: BLE001
        log.warning("collab redis unavailable; using in-process rooms", exc_info=True)
        return CollabHub()
