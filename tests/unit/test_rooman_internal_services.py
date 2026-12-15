"""Unit tests for Rooman-owned internal services: OllamaProvider, SmtpMailer, Rooman Sign."""

from __future__ import annotations

import io
import json
import logging
import smtplib
from typing import Any, Self

import httpx
import pytest
from pypdf import PdfReader

from trust.modules.contracts.signature import RoomanSignAdapter
from trust.modules.trust_ai.providers import (
    ModelRequest,
    OllamaProvider,
    PrivateRuntimeUnavailableError,
)
from trust.platform.identity.mailer import Email, MailDeliveryError, SmtpMailer
from trust.platform.sign.service import (
    GENESIS_HASH,
    build_certificate_pdf,
    compute_event_hash,
    verify_audit_chain,
)
from trust.shared.settings import Settings


def _ollama_settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "env": "development",
        "ai_private_provider": "ollama",
        "ai_ollama_base_url": "http://127.0.0.1:11434",
        "ai_ollama_model": "llama3.2:3b",
        "ai_ollama_num_ctx": 4096,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def test_ollama_provider_health_and_generate_mocked(caplog: pytest.LogCaptureFixture) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "llama3.2:3b"}]})
        if request.url.path == "/api/chat":
            payload = json.loads(request.content.decode("utf-8"))
            assert payload["model"] == "llama3.2:3b"
            assert payload["stream"] is False
            assert payload["options"]["num_ctx"] == 4096
            return httpx.Response(
                200,
                json={
                    "model": "llama3.2:3b",
                    "message": {"role": "assistant", "content": '{"risk": "low"}'},
                    "prompt_eval_count": 42,
                    "eval_count": 12,
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    provider = OllamaProvider(_ollama_settings(), transport=transport)

    health = provider.health()
    assert health.healthy is True
    assert "1 models" in health.detail

    with caplog.at_level(logging.INFO, logger="trust.ai.providers"):
        resp = provider.generate(
            ModelRequest(
                task_key="contract_review",
                system_prompt="SECRET_SYS_PROMPT",
                user_prompt="CONFIDENTIAL_CONTRACT_TEXT",
                model_id="llama3.2:3b",
            )
        )
    assert resp.provider_id == "ollama"
    assert resp.parsed_json == {"risk": "low"}
    assert resp.input_tokens == 42
    assert resp.output_tokens == 12
    assert "CONFIDENTIAL_CONTRACT_TEXT" not in caplog.text
    assert "SECRET_SYS_PROMPT" not in caplog.text


def test_ollama_provider_production_blocks_public_url_and_handles_failure() -> None:
    prod_public = OllamaProvider(
        Settings(
            env="production",
            database_url="postgresql+psycopg://u:p@db/t",
            migration_database_url="postgresql+psycopg://u:p@db/t",
            rabbitmq_url="amqp://u:p@mq/",
            s3_secret_key="s3-prod-secret",
            hash_pepper="pepper-prod-secret",
            signature_webhook_secret="sig-prod-secret",
            cors_origins="https://trust.rooman.net",
            allowed_hosts="trust.rooman.net",
            app_base_url="https://trust.rooman.net",
            jwt_private_key_pem=(
                "-----BEGIN " + "EC PRIVATE KEY-----\nTEST\n-----END " + "EC PRIVATE KEY-----"
            ),
            vault_kms_provider="hashicorp_transit",
            vault_kms_key_id="rooman-trust-vault",
            vault_transit_addr="https://vault.internal:8200",
            require_email_verification=True,
            cookie_secure=True,
            ai_ollama_base_url="https://public-llm.example.com",
            malware_scanner="clamav",
            clamav_host="clamav.internal",
            mailer_backend="smtp",
            smtp_host="smtp.internal",
            smtp_from_address="noreply@trust.rooman.net",
        )
    )
    assert prod_public.health().healthy is False
    with pytest.raises(PrivateRuntimeUnavailableError):
        prod_public.generate(
            ModelRequest(
                task_key="t",
                system_prompt="s",
                user_prompt="u",
                model_id="llama3.2:3b",
            )
        )

    def failing_handler(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    unreachable = OllamaProvider(
        _ollama_settings(ai_ollama_base_url="http://ollama:11434"),
        transport=httpx.MockTransport(failing_handler),
    )
    assert unreachable.health().healthy is False
    with pytest.raises(PrivateRuntimeUnavailableError):
        unreachable.generate(
            ModelRequest(
                task_key="t",
                system_prompt="s",
                user_prompt="u",
                model_id="llama3.2:3b",
            )
        )


def test_smtp_mailer_starttls_ssl_retries_and_permanent_bounce(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    class FakeSmtp:
        def __init__(self, host: str, port: int, timeout: float = 10.0, **_kw: Any) -> None:
            calls.append(f"init:{host}:{port}")

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def starttls(self, **_kw: Any) -> None:
            calls.append("starttls")

        def login(self, user: str, _pw: str) -> None:
            calls.append(f"login:{user}")

        def send_message(self, _msg: Any) -> None:
            calls.append("send")

    monkeypatch.setattr(smtplib, "SMTP", FakeSmtp)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSmtp)

    SmtpMailer(
        host="smtp.internal.rooman",
        port=587,
        username="relay",
        password="pw",
        use_tls=True,
    ).send(Email(to="a@rooman.net", subject="Hi", body="OTP 123456"))
    assert "starttls" in calls
    assert "send" in calls

    calls.clear()
    SmtpMailer(
        host="smtp.internal.rooman",
        port=465,
        use_tls=False,
        use_ssl=True,
    ).send(Email(to="a@rooman.net", subject="Hi", body="SSL"))
    assert "starttls" not in calls
    assert "send" in calls

    attempts = {"n": 0}

    class FlakySmtp(FakeSmtp):
        def send_message(self, _msg: Any) -> None:
            attempts["n"] += 1
            if attempts["n"] < 2:
                raise smtplib.SMTPResponseException(421, b"try again")

    monkeypatch.setattr(smtplib, "SMTP", FlakySmtp)
    SmtpMailer(host="smtp.internal.rooman", max_retries=2, use_tls=False).send(
        Email(to="a@rooman.net", subject="Retry", body="ok")
    )
    assert attempts["n"] == 2

    perm_attempts = {"n": 0}

    class BounceSmtp(FakeSmtp):
        def send_message(self, _msg: Any) -> None:
            perm_attempts["n"] += 1
            raise smtplib.SMTPResponseException(550, b"5.1.1 user unknown")

    monkeypatch.setattr(smtplib, "SMTP", BounceSmtp)
    with pytest.raises(MailDeliveryError) as exc_info:
        SmtpMailer(host="smtp.internal.rooman", max_retries=2, use_tls=False).send(
            Email(to="bad@rooman.net", subject="Bounce", body="no")
        )
    assert exc_info.value.permanent is True
    assert exc_info.value.smtp_code == 550
    assert perm_attempts["n"] == 1


def test_rooman_sign_audit_chain_pdf_and_adapter() -> None:
    h1 = compute_event_hash(
        prev_hash=GENESIS_HASH,
        seq_no=1,
        event_type="envelope_created",
        actor_email=None,
        payload={"signer_count": 1},
    )
    h2 = compute_event_hash(
        prev_hash=h1,
        seq_no=2,
        event_type="signer_signed",
        actor_email="alice@rooman.net",
        payload={"signature_type": "typed"},
    )
    events = [
        {
            "seq_no": 1,
            "event_type": "envelope_created",
            "actor_email": None,
            "payload": {"signer_count": 1},
            "prev_hash": GENESIS_HASH,
            "event_hash": h1,
        },
        {
            "seq_no": 2,
            "event_type": "signer_signed",
            "actor_email": "alice@rooman.net",
            "payload": {"signature_type": "typed"},
            "prev_hash": h1,
            "event_hash": h2,
        },
    ]
    assert verify_audit_chain(events)["valid"] is True

    tampered = [events[0], {**events[1], "payload": {"signature_type": "drawn"}}]
    res = verify_audit_chain(tampered)
    assert res["valid"] is False
    assert res["broken_at_seq"] == 2

    pdf_bytes = build_certificate_pdf(
        ["ROOMAN SIGN - CERTIFICATE OF COMPLETION", "Assurance: Simple Electronic Signature"]
    )
    reader = PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 1

    adapter = RoomanSignAdapter()
    assert adapter.provider_name == "rooman_sign"
