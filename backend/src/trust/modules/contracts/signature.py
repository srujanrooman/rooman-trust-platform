"""Signature provider port and verified sandbox adapter (SEC-20)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from trust.shared.errors import Forbidden, ValidationFailed


@dataclass(frozen=True)
class EnvelopeCreated:
    provider: str
    provider_envelope_id: str
    status: str


@dataclass(frozen=True)
class WebhookEvent:
    delivery_id: str
    envelope_id: str
    event_type: str  # signer.signed | envelope.completed | envelope.declined | envelope.expired
    signer_email: str | None


class SignatureProvider(Protocol):
    provider_name: str

    def create_envelope(
        self,
        contract_id: uuid.UUID,
        version_no: int,
        title: str,
        signers: list[dict[str, Any]],
    ) -> EnvelopeCreated: ...

    def verify_webhook(
        self,
        payload_bytes: bytes,
        signature_header: str,
        timestamp_header: str,
        secret: str,
        max_age_seconds: int,
        now_ts: int | None = None,
    ) -> WebhookEvent: ...

    def build_evidence_document(
        self,
        *,
        contract_id: uuid.UUID,
        version_no: int,
        title: str,
        envelope_id: str,
        signers: list[dict[str, Any]],
        completed_at: datetime,
    ) -> bytes: ...


def sign_webhook_payload(secret: str, timestamp: int, payload_bytes: bytes) -> str:
    """Compute `v1=<hex>` HMAC-SHA256 signature over `<timestamp>.<payload>`."""
    mac = hmac.new(
        secret.encode("utf-8"),
        f"{timestamp}.".encode() + payload_bytes,
        hashlib.sha256,
    ).hexdigest()
    return f"v1={mac}"


class SandboxSignatureAdapter:
    """Deterministic local/sandbox signature provider with real HMAC webhook verification."""

    provider_name = "sandbox"

    def create_envelope(
        self,
        contract_id: uuid.UUID,
        version_no: int,
        title: str,
        signers: list[dict[str, Any]],
    ) -> EnvelopeCreated:
        envelope_id = f"sbx_{uuid.uuid4().hex[:20]}"
        return EnvelopeCreated(
            provider=self.provider_name,
            provider_envelope_id=envelope_id,
            status="pending",
        )

    def verify_webhook(
        self,
        payload_bytes: bytes,
        signature_header: str,
        timestamp_header: str,
        secret: str,
        max_age_seconds: int,
        now_ts: int | None = None,
    ) -> WebhookEvent:
        if not signature_header or not timestamp_header:
            raise Forbidden("missing signature webhook headers", code="SIGNATURE_WEBHOOK_INVALID")
        try:
            ts = int(timestamp_header.strip())
        except ValueError as exc:
            raise Forbidden(
                "invalid signature webhook timestamp", code="SIGNATURE_WEBHOOK_INVALID"
            ) from exc
        current = int(time.time()) if now_ts is None else now_ts
        if abs(current - ts) > max_age_seconds:
            raise Forbidden("signature webhook timestamp expired", code="SIGNATURE_WEBHOOK_EXPIRED")

        expected = sign_webhook_payload(secret, ts, payload_bytes)
        if not hmac.compare_digest(expected, signature_header.strip()):
            raise Forbidden("invalid webhook signature", code="SIGNATURE_WEBHOOK_INVALID")

        try:
            data = json.loads(payload_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValidationFailed("malformed webhook payload") from exc

        delivery_id = str(data.get("delivery_id") or "").strip()
        envelope_id = str(data.get("envelope_id") or "").strip()
        event_type = str(data.get("event_type") or "").strip()
        if (
            not delivery_id
            or not envelope_id
            or event_type
            not in {
                "signer.signed",
                "envelope.completed",
                "envelope.declined",
                "envelope.expired",
            }
        ):
            raise ValidationFailed("webhook payload missing required event fields")

        signer_email = data.get("signer_email")
        return WebhookEvent(
            delivery_id=delivery_id,
            envelope_id=envelope_id,
            event_type=event_type,
            signer_email=str(signer_email).strip().lower() if signer_email else None,
        )

    def build_evidence_document(
        self,
        *,
        contract_id: uuid.UUID,
        version_no: int,
        title: str,
        envelope_id: str,
        signers: list[dict[str, Any]],
        completed_at: datetime,
    ) -> bytes:
        lines = [
            "ROOMAN TRUST - SIGNATURE EXECUTION CERTIFICATE (SANDBOX)",
            f"Contract ID: {contract_id}",
            f"Title: {title}",
            f"Version: v{version_no}",
            f"Provider: {self.provider_name}",
            f"Envelope ID: {envelope_id}",
            f"Completed At (UTC): {completed_at.isoformat()}",
            "",
            "Signers:",
        ]
        for s in signers:
            lines.append(
                f" - {s.get('name')} <{s.get('email')}> [{s.get('role', 'signer')}] "
                f"status={s.get('status')} signed_at={s.get('signed_at') or '-'}"
            )
        return ("\n".join(lines) + "\n").encode("utf-8")
