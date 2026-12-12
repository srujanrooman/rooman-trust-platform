"""Vault-backed sensitive field encryption for Form submissions (AES-256-GCM + AAD)."""

from __future__ import annotations

import base64
import json
import uuid
from typing import Any

from trust.modules.vault.crypto import (
    build_vault_key_provider,
    decrypt_secret,
    encrypt_secret,
)
from trust.shared.settings import Settings


def sensitive_field_keys(schema: dict[str, Any]) -> set[str]:
    keys: set[str] = set()
    for sec in schema.get("sections", []):
        for fld in sec.get("fields", []):
            if fld.get("sensitive"):
                keys.add(str(fld["key"]))
    return keys


def encrypt_sensitive_answers(
    settings: Settings,
    *,
    tenant_id: uuid.UUID,
    submission_id: uuid.UUID,
    schema: dict[str, Any],
    answers: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    sens_keys = sensitive_field_keys(schema)
    if not sens_keys:
        return dict(answers), []

    provider = build_vault_key_provider(settings)
    out = dict(answers)
    encrypted: list[str] = []
    for k in sorted(sens_keys):
        if k not in out or out[k] is None:
            continue
        val = out[k]
        if isinstance(val, dict) and val.get("__enc__") is True:
            encrypted.append(k)
            continue
        plaintext = json.dumps(val, separators=(",", ":")).encode("utf-8")
        sealed = encrypt_secret(
            provider,
            tenant_id=tenant_id,
            item_id=submission_id,
            plaintext=plaintext,
        )
        out[k] = {
            "__enc__": True,
            "v": sealed.enc_version,
            "n": base64.b64encode(sealed.nonce).decode("ascii"),
            "c": base64.b64encode(sealed.ciphertext).decode("ascii"),
            "k": base64.b64encode(sealed.wrapped_dek).decode("ascii"),
            "ref": sealed.key_ref,
        }
        encrypted.append(k)
    return out, encrypted


def decrypt_sensitive_answers(
    settings: Settings,
    *,
    tenant_id: uuid.UUID,
    submission_id: uuid.UUID,
    answers: dict[str, Any],
) -> dict[str, Any]:
    has_enc = any(isinstance(v, dict) and v.get("__enc__") is True for v in answers.values())
    if not has_enc:
        return dict(answers)

    provider = build_vault_key_provider(settings)
    out = dict(answers)
    for k, v in list(out.items()):
        if not (isinstance(v, dict) and v.get("__enc__") is True):
            continue
        raw = decrypt_secret(
            provider,
            tenant_id=tenant_id,
            item_id=submission_id,
            enc_version=int(v["v"]),
            nonce=base64.b64decode(v["n"]),
            ciphertext=base64.b64decode(v["c"]),
            wrapped_dek=base64.b64decode(v["k"]),
            key_ref=str(v["ref"]),
        )
        out[k] = json.loads(raw.decode("utf-8"))
    return out
