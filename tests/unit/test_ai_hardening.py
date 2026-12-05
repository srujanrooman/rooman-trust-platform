"""Unit tests for Step 18.8 Trust AI security hardening."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from trust.modules.trust_ai.providers import (
    ApprovedCloudProvider,
    ModelRequest,
    PrivateRuntimeProvider,
    PrivateRuntimeUnavailableError,
    ProviderUnavailableError,
)
from trust.modules.trust_ai.routing import redact_for_cloud
from trust.shared.settings import Settings


def _cloud_settings() -> Settings:
    return Settings(
        app_env="test",
        jwt_secret="test-secret-please-change-0123456789",
        vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        ai_allow_cloud_providers=True,
        ai_cloud_provider="openai",
        ai_cloud_api_key=SecretStr("sk-super-secret-api-key-1234567890"),
        ai_cloud_zdr_approved=True,
    )


def _private_settings(timeout_seconds: float = 30.0) -> Settings:
    return Settings(
        app_env="test",
        jwt_secret="test-secret-please-change-0123456789",
        vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        ai_private_runtime_url="http://private-llm.invalid",
        ai_provider_timeout_seconds=timeout_seconds,
    )


def _req(timeout_seconds: float = 10.0) -> ModelRequest:
    return ModelRequest(
        task_key="contract_summary",
        system_prompt="sys",
        user_prompt="usr",
        model_id="cloud-default",
        timeout_seconds=timeout_seconds,
    )


class _AsyncCallbackTransport(httpx.AsyncBaseTransport):
    def __init__(
        self,
        handler: Callable[[httpx.Request], Any],
    ) -> None:
        self._handler = handler

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._handler(request)


class _TrackedBodyStream(httpx.AsyncByteStream):
    def __init__(
        self, gen: Callable[[], AsyncIterator[bytes]], tracker: dict[str, Any]
    ) -> None:
        self._gen = gen
        self._tracker = tracker

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self._gen():
            yield chunk

    async def aclose(self) -> None:
        self._tracker["closed"] = True
        self._tracker["in_flight"] = max(0, self._tracker["in_flight"] - 1)


def test_settings_lease_and_timeout_bounds_validation() -> None:
    with pytest.raises(ValueError, match="ai_worker_lease_ttl_seconds"):
        Settings(
            app_env="test",
            jwt_secret="test-secret-please-change-0123456789",
            vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
            ai_provider_timeout_seconds=30.0,
            ai_worker_lease_ttl_seconds=30,
        )

    s = Settings(
        app_env="test",
        jwt_secret="test-secret-please-change-0123456789",
        vault_master_key="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        ai_provider_timeout_seconds=25.0,
        ai_worker_lease_ttl_seconds=90,
        ai_job_max_retries=2,
    )
    assert s.ai_worker_lease_ttl_seconds == 90
    assert s.ai_job_max_retries == 2


def test_approved_cloud_provider_normalizes_expected_errors_without_leaking_secrets() -> (
    None
):
    settings = _cloud_settings()
    secret_val = "sk-super-secret-api-key-1234567890"

    # 1. Timeout
    def _raise_timeout(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout(f"timeout with {secret_val}")

    with pytest.raises(ProviderUnavailableError) as exc_to:
        ApprovedCloudProvider(
            settings, transport=httpx.MockTransport(_raise_timeout)
        ).generate(_req())
    assert secret_val not in str(exc_to.value)

    # 2. Connection error
    def _raise_conn(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    with pytest.raises(ProviderUnavailableError):
        ApprovedCloudProvider(
            settings, transport=httpx.MockTransport(_raise_conn)
        ).generate(_req())

    # 3. Non-success HTTP status
    with pytest.raises(ProviderUnavailableError):
        ApprovedCloudProvider(
            settings,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(502, text="bad gateway")
            ),
        ).generate(_req())

    # 4. Malformed JSON response
    with pytest.raises(ProviderUnavailableError):
        ApprovedCloudProvider(
            settings,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=b"not-json")
            ),
        ).generate(_req())

    # 5. Malformed response structure
    with pytest.raises(ProviderUnavailableError):
        ApprovedCloudProvider(
            settings,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"choices": "not-a-list"})
            ),
        ).generate(_req())

    # 6. Unrelated programming error is NOT masked into ProviderUnavailableError
    def _raise_bug(_: httpx.Request) -> httpx.Response:
        raise RuntimeError("bug in caller")

    with pytest.raises(RuntimeError, match="bug in caller"):
        ApprovedCloudProvider(
            settings, transport=httpx.MockTransport(_raise_bug)
        ).generate(_req())

    # 7. External cancellation is NOT masked into ProviderUnavailableError
    async def _raise_cancel(_: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        ApprovedCloudProvider(
            settings, transport=_AsyncCallbackTransport(_raise_cancel)
        ).generate(_req())


def test_private_runtime_provider_normalizes_errors_and_propagates_bugs_and_cancellation() -> (
    None
):
    settings = _private_settings()

    with pytest.raises(PrivateRuntimeUnavailableError):
        PrivateRuntimeProvider(
            settings,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(503, text="unavailable")
            ),
        ).generate(_req())

    with pytest.raises(PrivateRuntimeUnavailableError):
        PrivateRuntimeProvider(
            settings,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=b"{bad")
            ),
        ).generate(_req())

    with pytest.raises(PrivateRuntimeUnavailableError):
        PrivateRuntimeProvider(
            settings,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, json={"choices": "bad"})
            ),
        ).generate(_req())

    def _raise_bug(_: httpx.Request) -> httpx.Response:
        raise RuntimeError("private bug")

    with pytest.raises(RuntimeError, match="private bug"):
        PrivateRuntimeProvider(
            settings, transport=httpx.MockTransport(_raise_bug)
        ).generate(_req())

    async def _raise_cancel(_: httpx.Request) -> httpx.Response:
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        PrivateRuntimeProvider(
            settings, transport=_AsyncCallbackTransport(_raise_cancel)
        ).generate(_req())


def test_providers_enforce_effective_timeout_and_reject_invalid_timeouts_and_active_loop() -> (
    None
):
    seen_timeouts: list[dict[str, float]] = []
    valid_payload = {
        "model": "m1",
        "choices": [
            {
                "message": {
                    "content": json.dumps(
                        {
                            "task_key": "contract_summary",
                            "summary": "ok",
                            "findings": [],
                            "citations": [],
                            "confidence": 0.9,
                        }
                    )
                }
            }
        ],
        "usage": {"prompt_tokens": 5, "completion_tokens": 5},
    }

    def _capture(request: httpx.Request) -> httpx.Response:
        seen_timeouts.append(request.extensions["timeout"])
        return httpx.Response(200, json=valid_payload)

    cloud_settings = _cloud_settings()  # default ai_provider_timeout_seconds=30.0
    priv_settings = _private_settings(timeout_seconds=30.0)

    ApprovedCloudProvider(
        cloud_settings, transport=httpx.MockTransport(_capture)
    ).generate(_req(timeout_seconds=7.5))
    ApprovedCloudProvider(
        cloud_settings, transport=httpx.MockTransport(_capture)
    ).generate(_req(timeout_seconds=60.0))
    PrivateRuntimeProvider(
        priv_settings, transport=httpx.MockTransport(_capture)
    ).generate(_req(timeout_seconds=4.25))

    assert seen_timeouts[0]["read"] == 7.5
    assert seen_timeouts[1]["read"] == 30.0
    assert seen_timeouts[2]["read"] == 4.25

    for bad in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="timeout_seconds"):
            ApprovedCloudProvider(
                cloud_settings, transport=httpx.MockTransport(_capture)
            ).generate(_req(timeout_seconds=bad))
        with pytest.raises(ValueError, match="timeout_seconds"):
            PrivateRuntimeProvider(
                priv_settings, transport=httpx.MockTransport(_capture)
            ).generate(_req(timeout_seconds=bad))

    async def _call_inside_loop() -> None:
        ApprovedCloudProvider(
            cloud_settings, transport=httpx.MockTransport(_capture)
        ).generate(_req())

    with pytest.raises(RuntimeError, match="active event loop"):
        asyncio.run(_call_inside_loop())


def test_providers_hard_deadline_closes_stream_on_delayed_headers_body_stall_and_trickling() -> (
    None
):
    cloud_settings = _cloud_settings()
    priv_settings = _private_settings()

    # 1. Delayed headers > effective_timeout
    header_tracker: dict[str, Any] = {"cancelled": False, "in_flight": 0}

    async def _delayed_headers(_: httpx.Request) -> httpx.Response:
        header_tracker["in_flight"] += 1
        try:
            await asyncio.sleep(1.0)
            return httpx.Response(200, json={"choices": []})
        except asyncio.CancelledError:
            header_tracker["cancelled"] = True
            raise
        finally:
            header_tracker["in_flight"] -= 1

    t0 = time.monotonic()
    with pytest.raises(ProviderUnavailableError):
        ApprovedCloudProvider(
            cloud_settings, transport=_AsyncCallbackTransport(_delayed_headers)
        ).generate(_req(timeout_seconds=0.06))
    assert time.monotonic() - t0 < 0.4
    assert header_tracker["cancelled"] is True
    assert header_tracker["in_flight"] == 0

    # 2. Silent body stall after headers sent immediately
    stall_tracker: dict[str, Any] = {"closed": False, "in_flight": 0}

    async def _silent_stall(_: httpx.Request) -> httpx.Response:
        stall_tracker["in_flight"] += 1

        async def _gen() -> AsyncIterator[bytes]:
            yield b'{"choices": ['
            await asyncio.sleep(1.0)
            yield b"]}"

        return httpx.Response(200, stream=_TrackedBodyStream(_gen, stall_tracker))

    t1 = time.monotonic()
    with pytest.raises(PrivateRuntimeUnavailableError):
        PrivateRuntimeProvider(
            priv_settings, transport=_AsyncCallbackTransport(_silent_stall)
        ).generate(_req(timeout_seconds=0.06))
    assert time.monotonic() - t1 < 0.4
    assert stall_tracker["closed"] is True
    assert stall_tracker["in_flight"] == 0

    # 3. Trickling response (chunks every 0.015s > 0.06s total)
    trickle_tracker: dict[str, Any] = {"closed": False, "in_flight": 0}

    async def _trickle(_: httpx.Request) -> httpx.Response:
        trickle_tracker["in_flight"] += 1

        async def _gen() -> AsyncIterator[bytes]:
            for _ in range(100):
                yield b" "
                await asyncio.sleep(0.015)

        return httpx.Response(200, stream=_TrackedBodyStream(_gen, trickle_tracker))

    t2 = time.monotonic()
    with pytest.raises(ProviderUnavailableError):
        ApprovedCloudProvider(
            cloud_settings, transport=_AsyncCallbackTransport(_trickle)
        ).generate(_req(timeout_seconds=0.06))
    assert time.monotonic() - t2 < 0.4
    assert trickle_tracker["closed"] is True
    assert trickle_tracker["in_flight"] == 0


def test_redact_for_cloud_strips_secrets_and_pii_markers() -> None:
    raw = (
        "Contract Title sk-abcdefghij1234567890 "
        "Bearer abcdefghij1234567890 "
        "SSN 123-45-6789"
    )
    red = redact_for_cloud(raw)
    assert "sk-abcdefghij1234567890" not in red.text
    assert "Bearer abcdefghij1234567890" not in red.text
    assert "123-45-6789" not in red.text
    assert red.counts["BEARER_OR_KEY"] == 2
    assert red.counts["TAX_OR_GOV_ID"] == 1
