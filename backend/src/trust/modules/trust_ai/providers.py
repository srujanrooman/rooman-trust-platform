"""Provider-neutral `ModelProvider` port and concrete adapters (isolated inside `trust_ai`)."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import math
import time
from collections.abc import Coroutine
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Protocol, TypeVar
from urllib.parse import urlparse

import httpx

from trust.shared.errors import DomainError
from trust.shared.settings import Settings

log = logging.getLogger("trust.ai.providers")


class PrivateRuntimeUnavailableError(DomainError):
    status = 503
    code = "PRIVATE_RUNTIME_UNAVAILABLE"
    title = "Private AI runtime unavailable"


class ProviderUnavailableError(DomainError):
    status = 503
    code = "PROVIDER_UNAVAILABLE"
    title = "Approved AI provider unavailable"


@dataclass(frozen=True)
class ProviderCapabilities:
    provider_id: str
    hosting_tier: str  # "private" | "cloud" | "deterministic"
    supports_json_mode: bool
    max_context_tokens: int
    zdr_approved: bool = False


@dataclass(frozen=True)
class ProviderHealth:
    healthy: bool
    detail: str = "ok"


@dataclass(frozen=True)
class ModelRequest:
    task_key: str
    system_prompt: str
    user_prompt: str
    model_id: str
    temperature: float = 0.0
    max_output_tokens: int = 1024
    timeout_seconds: float = 30.0


@dataclass(frozen=True)
class ModelResponse:
    provider_id: str
    model_id: str
    model_version: str
    raw_text: str
    parsed_json: dict[str, Any] | None
    input_tokens: int
    output_tokens: int
    latency_ms: int
    estimated_cost_usd: Decimal = Decimal("0.000000")
    metadata: dict[str, Any] = field(default_factory=dict)


class ModelProvider(Protocol):
    def capabilities(self) -> ProviderCapabilities: ...
    def health(self) -> ProviderHealth: ...
    def generate(self, request: ModelRequest) -> ModelResponse: ...


class DeterministicRuleProvider:
    """Offline deterministic provider for CI/testing without external network calls."""

    def __init__(self, provider_id: str = "deterministic-local") -> None:
        self._provider_id = provider_id

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=self._provider_id,
            hosting_tier="private",
            supports_json_mode=True,
            max_context_tokens=32_768,
            zdr_approved=True,
        )

    def health(self) -> ProviderHealth:
        return ProviderHealth(healthy=True, detail="deterministic-ready")

    def generate(self, request: ModelRequest) -> ModelResponse:
        t0 = time.monotonic()
        payload: dict[str, Any] = {
            "task_key": request.task_key,
            "summary": "Deterministic baseline output (no external LLM call).",
            "findings": [],
            "citations": [],
            "confidence": 0.5,
        }
        raw = json.dumps(payload)
        elapsed_ms = max(1, int((time.monotonic() - t0) * 1000))
        return ModelResponse(
            provider_id=self._provider_id,
            model_id="rule-baseline-v1",
            model_version="1.0",
            raw_text=raw,
            parsed_json=payload,
            input_tokens=max(1, len(request.user_prompt) // 4),
            output_tokens=max(1, len(raw) // 4),
            latency_ms=elapsed_ms,
        )


def _effective_timeout(configured_timeout: float, requested_timeout: float) -> float:
    if not math.isfinite(requested_timeout) or requested_timeout <= 0.0:
        raise ValueError("request.timeout_seconds must be positive and finite")
    if not math.isfinite(configured_timeout) or configured_timeout <= 0.0:
        raise ValueError("configured provider timeout must be positive and finite")
    return min(configured_timeout, requested_timeout)


T = TypeVar("T")


def _run_sync(coro: Coroutine[Any, Any, T]) -> T:  # noqa: UP047 - supports older mypy
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    coro.close()
    raise RuntimeError(
        "synchronous ModelProvider.generate() cannot be called inside an active event loop"
    )


async def _post_chat_completion_with_deadline(
    *,
    url: str,
    headers: dict[str, str] | None,
    body: dict[str, Any],
    timeout_seconds: float,
    base_url: str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    unavailable_exc: type[DomainError],
    provider_label: str,
) -> dict[str, Any]:
    client_kwargs: dict[str, Any] = {"timeout": timeout_seconds}
    if base_url is not None:
        client_kwargs["base_url"] = base_url
    if transport is not None:
        client_kwargs["transport"] = transport

    try:
        async with (
            asyncio.timeout(timeout_seconds),
            httpx.AsyncClient(**client_kwargs) as client,
            client.stream("POST", url, headers=headers, json=body) as resp,
        ):
            resp.raise_for_status()
            raw_bytes = await resp.aread()
            data = json.loads(raw_bytes.decode("utf-8"))
    except (TimeoutError, httpx.HTTPError) as exc:
        raise unavailable_exc(f"{provider_label} request failed") from exc
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise unavailable_exc(f"{provider_label} returned invalid JSON") from exc

    if not isinstance(data, dict) or not isinstance(data.get("choices"), list):
        raise unavailable_exc(f"{provider_label} returned malformed payload")
    choice = (data.get("choices") or [{}])[0]
    if not isinstance(choice, dict):
        raise unavailable_exc(f"{provider_label} returned malformed choice")
    return data


class PrivateRuntimeProvider:
    """Private VPC / self-hosted OpenAI-compatible runtime (vLLM / TGI / Ollama). Fails closed."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._url = (settings.ai_private_runtime_url or "").rstrip("/")
        self._model = settings.ai_private_runtime_model
        self._timeout = settings.ai_provider_timeout_seconds
        self._transport = transport

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id="private-runtime",
            hosting_tier="private",
            supports_json_mode=True,
            max_context_tokens=32_768,
            zdr_approved=True,
        )

    def health(self) -> ProviderHealth:
        if not self._url:
            return ProviderHealth(
                healthy=False, detail="TRUST_AI_PRIVATE_RUNTIME_URL not configured"
            )
        return ProviderHealth(healthy=True, detail="configured")

    def generate(self, request: ModelRequest) -> ModelResponse:
        effective_timeout = _effective_timeout(self._timeout, request.timeout_seconds)
        if not self._url:
            raise PrivateRuntimeUnavailableError("private AI runtime is not configured")
        t0 = time.monotonic()
        body = {
            "model": request.model_id or self._model,
            "temperature": request.temperature,
            "max_tokens": request.max_output_tokens,
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
        }
        data = _run_sync(
            _post_chat_completion_with_deadline(
                url=f"{self._url}/v1/chat/completions",
                headers=None,
                body=body,
                timeout_seconds=effective_timeout,
                transport=self._transport,
                unavailable_exc=PrivateRuntimeUnavailableError,
                provider_label="private AI runtime",
            )
        )
        choice = (data.get("choices") or [{}])[0]
        raw_text = str((choice.get("message") or {}).get("content") or "")
        usage = data.get("usage") or {}
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            parsed = None
        return ModelResponse(
            provider_id="private-runtime",
            model_id=str(data.get("model") or request.model_id or self._model),
            model_version="private-v1",
            raw_text=raw_text,
            parsed_json=parsed if isinstance(parsed, dict) else None,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=max(1, int((time.monotonic() - t0) * 1000)),
        )


def _is_internal_ollama_url(raw_url: str) -> bool:
    """Ensure Ollama base URL targets loopback, private RFC1918/ULA, or internal service hostnames."""
    parsed = urlparse(raw_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in {"localhost", "ollama", "host.docker.internal"} or host.endswith(
        (".local", ".internal", ".lan", ".corp")
    ):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local
    except ValueError:
        # Single-label internal Docker/K8s service names (no dots) are allowed; public FQDNs are blocked.
        return "." not in host


async def _ollama_get_tags(
    url: str,
    timeout_seconds: float,
    transport: httpx.AsyncBaseTransport | None,
) -> dict[str, Any]:
    timeout = httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 5.0))
    async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
        resp = await client.get(f"{url}/api/tags")
        resp.raise_for_status()
        data = resp.json()
    if not isinstance(data, dict):
        raise PrivateRuntimeUnavailableError("Ollama /api/tags returned invalid payload")
    return data


async def _ollama_post_chat(
    *,
    url: str,
    body: dict[str, Any],
    timeout_seconds: float,
    transport: httpx.AsyncBaseTransport | None,
) -> dict[str, Any]:
    timeout = httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 5.0))
    try:
        async with httpx.AsyncClient(timeout=timeout, transport=transport) as client:
            resp = await client.post(f"{url}/api/chat", json=body)
            resp.raise_for_status()
            data = resp.json()
    except (TimeoutError, httpx.HTTPError) as exc:
        raise PrivateRuntimeUnavailableError("Ollama inference request failed") from exc
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError) as exc:
        raise PrivateRuntimeUnavailableError("Ollama returned invalid JSON") from exc
    if not isinstance(data, dict) or not isinstance(data.get("message"), dict):
        raise PrivateRuntimeUnavailableError("Ollama returned malformed payload")
    return data


class OllamaProvider:
    """First-class Rooman-owned local Ollama inference provider."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._env = settings.env
        self._url = (settings.ai_ollama_base_url or settings.ai_private_runtime_url or "").rstrip(
            "/"
        )
        self._model = settings.ai_ollama_model
        self._num_ctx = settings.ai_ollama_num_ctx
        self._timeout = settings.ai_provider_timeout_seconds
        self._transport = transport

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id="ollama",
            hosting_tier="private",
            supports_json_mode=True,
            max_context_tokens=self._num_ctx,
            zdr_approved=True,
        )

    def _validate_url(self) -> str | None:
        if not self._url:
            return "TRUST_AI_OLLAMA_BASE_URL not configured"
        if self._env == "production" and not _is_internal_ollama_url(self._url):
            return "Ollama URL must be loopback or private/internal network in production"
        return None

    def health(self) -> ProviderHealth:
        err = self._validate_url()
        if err:
            return ProviderHealth(healthy=False, detail=err)
        try:
            data = _run_sync(
                _ollama_get_tags(
                    self._url,
                    timeout_seconds=min(self._timeout, 5.0),
                    transport=self._transport,
                )
            )
            models = [m.get("name") for m in (data.get("models") or []) if isinstance(m, dict)]
            return ProviderHealth(
                healthy=True,
                detail=f"ollama reachable ({len(models)} models)",
            )
        except (TimeoutError, httpx.HTTPError, PrivateRuntimeUnavailableError) as exc:
            return ProviderHealth(healthy=False, detail=f"ollama unreachable: {type(exc).__name__}")

    def generate(self, request: ModelRequest) -> ModelResponse:
        err = self._validate_url()
        if err:
            raise PrivateRuntimeUnavailableError(err)
        effective_timeout = _effective_timeout(self._timeout, request.timeout_seconds)
        target_model = request.model_id or self._model
        t0 = time.monotonic()
        body = {
            "model": target_model,
            "stream": False,
            "format": "json",
            "options": {
                "num_ctx": self._num_ctx,
                "num_predict": request.max_output_tokens,
                "temperature": request.temperature,
            },
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
        }
        data = _run_sync(
            _ollama_post_chat(
                url=self._url,
                body=body,
                timeout_seconds=effective_timeout,
                transport=self._transport,
            )
        )
        raw_text = str((data.get("message") or {}).get("content") or "")
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            parsed = None
        input_tokens = int(data.get("prompt_eval_count") or 0)
        output_tokens = int(data.get("eval_count") or 0)
        latency_ms = max(1, int((time.monotonic() - t0) * 1000))
        log.info(
            "ollama inference complete task=%s model=%s latency_ms=%d in_tokens=%d out_tokens=%d",
            request.task_key,
            str(data.get("model") or target_model),
            latency_ms,
            input_tokens,
            output_tokens,
        )
        return ModelResponse(
            provider_id="ollama",
            model_id=str(data.get("model") or target_model),
            model_version="ollama-local",
            raw_text=raw_text,
            parsed_json=parsed if isinstance(parsed, dict) else None,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            latency_ms=latency_ms,
        )


class ApprovedCloudProvider:
    """Approved zero-data-retention cloud LLM adapter. Never instantiated or called under private_only."""

    def __init__(
        self,
        settings: Settings,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._enabled = settings.ai_allow_cloud_providers
        self._provider = settings.ai_cloud_provider
        self._zdr = settings.ai_cloud_zdr_approved
        self._api_key = (
            settings.ai_cloud_api_key.get_secret_value() if settings.ai_cloud_api_key else None
        )
        self._model = settings.ai_cloud_model
        self._timeout = settings.ai_provider_timeout_seconds
        self._transport = transport

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            provider_id=f"cloud-{self._provider}",
            hosting_tier="cloud",
            supports_json_mode=True,
            max_context_tokens=128_000,
            zdr_approved=self._zdr,
        )

    def health(self) -> ProviderHealth:
        if not self._enabled:
            return ProviderHealth(healthy=False, detail="cloud AI disabled by platform policy")
        if self._provider == "none" or not self._api_key or not self._zdr:
            return ProviderHealth(
                healthy=False, detail="cloud provider not configured or ZDR unapproved"
            )
        return ProviderHealth(healthy=True, detail="configured")

    def generate(self, request: ModelRequest) -> ModelResponse:
        effective_timeout = _effective_timeout(self._timeout, request.timeout_seconds)
        h = self.health()
        if not h.healthy:
            raise ProviderUnavailableError(h.detail)
        if self._transport is None:
            raise ProviderUnavailableError(
                "cloud HTTP endpoint adapter requires configured transport"
            )
        t0 = time.monotonic()
        data = _run_sync(
            _post_chat_completion_with_deadline(
                url="/v1/chat/completions",
                base_url="https://api.cloud.invalid",
                headers={"Authorization": f"Bearer {self._api_key}"},
                body={
                    "model": request.model_id or self._model,
                    "temperature": request.temperature,
                    "max_tokens": request.max_output_tokens,
                    "messages": [
                        {"role": "system", "content": request.system_prompt},
                        {"role": "user", "content": request.user_prompt},
                    ],
                },
                timeout_seconds=effective_timeout,
                transport=self._transport,
                unavailable_exc=ProviderUnavailableError,
                provider_label="approved cloud AI provider",
            )
        )
        choice = (data.get("choices") or [{}])[0]
        raw_text = str((choice.get("message") or {}).get("content") or "")
        usage = data.get("usage") or {}
        try:
            parsed = json.loads(raw_text)
        except json.JSONDecodeError:
            parsed = None
        return ModelResponse(
            provider_id=f"cloud-{self._provider}",
            model_id=str(data.get("model") or request.model_id or self._model),
            model_version="cloud-v1",
            raw_text=raw_text,
            parsed_json=parsed if isinstance(parsed, dict) else None,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            latency_ms=max(1, int((time.monotonic() - t0) * 1000)),
        )
