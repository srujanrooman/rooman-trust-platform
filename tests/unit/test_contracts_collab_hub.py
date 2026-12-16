"""CollabHub: single-process rooms and multi-worker fan-out over a shared Redis pub/sub bus.

``fakeredis`` provides a real (in-memory) pub/sub server; two hubs sharing one server model two
worker processes. Async code is driven with ``asyncio.run`` so no pytest plugin is required.
"""

from __future__ import annotations

import asyncio
from typing import Any

import fakeredis
import pytest

from trust.modules.contracts.collab import (
    PRESENCE_PREFIX,
    CollabConn,
    CollabHub,
    build_collab_hub,
)

ROOM = "tenant-1:contract-1"


class FakeWs:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.sent.append(payload)


class BrokenWs(FakeWs):
    async def send_json(self, payload: dict[str, Any]) -> None:
        raise RuntimeError("peer went away")


def _conn(user: str, ws: FakeWs | None = None) -> CollabConn:
    return CollabConn(ws or FakeWs(), user)  # type: ignore[arg-type]


def _drafts(ws: FakeWs) -> list[dict[str, Any]]:
    return [m for m in ws.sent if m.get("type") == "draft_sync"]


async def _settle(seconds: float = 0.3) -> None:
    await asyncio.sleep(seconds)


def test_single_process_hub_delivers_to_peers_but_not_origin() -> None:
    async def run() -> None:
        hub = CollabHub()
        a, b = _conn("alice"), _conn("bob")
        await hub.join(ROOM, a)
        await hub.join(ROOM, b)
        await hub.publish(ROOM, {"type": "draft_sync", "body_text": "hi"}, origin=a)
        assert _drafts(a.ws) == []  # type: ignore[arg-type]
        assert [m["body_text"] for m in _drafts(b.ws)] == ["hi"]  # type: ignore[arg-type]
        assert await hub.active_users(ROOM) == ["alice", "bob"]
        await hub.leave(ROOM, a)
        assert await hub.active_users(ROOM) == ["bob"]
        assert b.ws.sent[-1] == {"type": "presence", "active_users": ["bob"]}  # type: ignore[attr-defined]

    asyncio.run(run())


def test_rooms_are_isolated_and_a_broken_peer_does_not_break_the_sender() -> None:
    async def run() -> None:
        hub = CollabHub()
        a, b, stale = _conn("a"), _conn("b"), _conn("s", BrokenWs())
        other = _conn("x")
        await hub.join(ROOM, a)
        await hub.join(ROOM, stale)
        await hub.join(ROOM, b)
        await hub.join("tenant-2:contract-9", other)
        await hub.publish(ROOM, {"type": "draft_sync", "body_text": "z"}, origin=a)
        assert len(_drafts(b.ws)) == 1  # type: ignore[arg-type]
        assert _drafts(other.ws) == []  # type: ignore[arg-type]

    asyncio.run(run())


def test_two_workers_share_drafts_and_presence_through_redis() -> None:
    async def run() -> None:
        server = fakeredis.FakeServer()
        w1 = CollabHub(fakeredis.FakeAsyncRedis(server=server, decode_responses=True))
        w2 = CollabHub(fakeredis.FakeAsyncRedis(server=server, decode_responses=True))
        try:
            alice, bob = _conn("alice"), _conn("bob")
            await w1.join(ROOM, alice)  # connected to worker 1
            await w2.join(ROOM, bob)  # connected to worker 2
            await _settle()

            await w1.publish(ROOM, {"type": "draft_sync", "body_text": "from w1"}, origin=alice)
            await _settle()
            assert [m["body_text"] for m in _drafts(bob.ws)] == ["from w1"]  # type: ignore[arg-type]
            assert _drafts(alice.ws) == []  # type: ignore[arg-type]  # never echoed to the origin

            # presence is global, not per worker
            assert await w1.active_users(ROOM) == ["alice", "bob"]
            assert await w2.active_users(ROOM) == ["alice", "bob"]
            assert alice.ws.sent[-1]["active_users"] == ["alice", "bob"]  # type: ignore[attr-defined]

            await w2.leave(ROOM, bob)
            await _settle()
            assert await w1.active_users(ROOM) == ["alice"]
            assert alice.ws.sent[-1]["active_users"] == ["alice"]  # type: ignore[attr-defined]
        finally:
            await w1.close()
            await w2.close()

    asyncio.run(run())


def test_redis_outage_degrades_to_local_delivery() -> None:
    class DownRedis:
        def pubsub(self) -> Any:
            raise ConnectionError("redis down")

        async def publish(self, *_: Any) -> None:
            raise ConnectionError("redis down")

        async def hset(self, *_: Any) -> None:
            raise ConnectionError("redis down")

        async def expire(self, *_: Any) -> None:
            raise ConnectionError("redis down")

        async def hvals(self, *_: Any) -> list[str]:
            raise ConnectionError("redis down")

        async def hdel(self, *_: Any) -> None:
            raise ConnectionError("redis down")

        async def aclose(self) -> None:
            return None

    async def run() -> None:
        hub = CollabHub(DownRedis())
        a, b = _conn("a"), _conn("b")
        await hub.join(ROOM, a)
        await hub.join(ROOM, b)
        await hub.publish(ROOM, {"type": "draft_sync", "body_text": "still works"}, origin=a)
        assert [m["body_text"] for m in _drafts(b.ws)] == ["still works"]  # type: ignore[arg-type]
        assert await hub.active_users(ROOM) == ["a", "b"]
        await hub.close()

    asyncio.run(run())


def test_foreign_or_garbled_redis_frames_are_ignored() -> None:
    async def run() -> None:
        server = fakeredis.FakeServer()
        redis = fakeredis.FakeAsyncRedis(server=server, decode_responses=True)
        hub = CollabHub(fakeredis.FakeAsyncRedis(server=server, decode_responses=True))
        try:
            b = _conn("b")
            await hub.join(ROOM, b)
            await _settle()
            await redis.publish("trust:collab:evt:" + ROOM, "}{ not json")
            await redis.publish("trust:collab:evt:" + ROOM, '{"payload": "not-a-dict"}')
            await _settle()
            assert _drafts(b.ws) == []  # type: ignore[arg-type]
            # the subscriber survived and still delivers valid frames
            await redis.publish(
                "trust:collab:evt:" + ROOM,
                '{"payload": {"type": "draft_sync", "body_text": "ok"}, "skip": null}',
            )
            await _settle()
            assert [m["body_text"] for m in _drafts(b.ws)] == ["ok"]  # type: ignore[arg-type]
        finally:
            await hub.close()
            await redis.aclose()

    asyncio.run(run())


def test_build_collab_hub_without_redis_url_is_in_process() -> None:
    hub = build_collab_hub(None)
    assert hub._redis is None  # noqa: SLF001
    assert PRESENCE_PREFIX.startswith("trust:collab:")


@pytest.mark.parametrize("url", ["redis://localhost:6379/0"])
def test_build_collab_hub_with_redis_url_builds_a_redis_backed_hub(url: str) -> None:
    hub = build_collab_hub(url)
    assert hub._redis is not None  # noqa: SLF001
