"""Recursive secret and credential redaction for security events, exports, mail, and SIEM."""

from __future__ import annotations

from typing import Any

SENSITIVE_KEY_FRAGMENTS = (
    "password",
    "secret",
    "token",
    "wrapped_dek",
    "ciphertext",
    "nonce",
    "recovery_code",
    "totp",
    "private_key",
    "authorization",
    "api_key",
    "bind_password",
    "hmac",
)


def _is_sensitive_key(key: str) -> bool:
    low = key.lower()
    return any(frag in low for frag in SENSITIVE_KEY_FRAGMENTS)


def redact_value(val: Any) -> Any:
    if isinstance(val, dict):
        return redact_dict(val)
    if isinstance(val, list):
        return [redact_value(v) for v in val]
    if isinstance(val, str) and (
        val.startswith("scim_") or val.startswith("rtk_") or val.startswith("sk_live_")
    ):
        return "[REDACTED]"
    return val


def redact_dict(data: dict[str, Any] | None) -> dict[str, Any]:
    if not data:
        return {}
    cleaned: dict[str, Any] = {}
    for k, v in data.items():
        if _is_sensitive_key(str(k)):
            cleaned[str(k)] = "[REDACTED]"
        else:
            cleaned[str(k)] = redact_value(v)
    return cleaned
