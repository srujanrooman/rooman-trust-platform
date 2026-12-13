"""Backwards-compatible re-export of shared HashiCorp Vault Transit KMS client."""

from __future__ import annotations

from trust.shared.kms_transit import (
    HashiCorpTransitKmsClient,
    _encode_context,
    _validate_key_id,
    _validate_mount,
    parse_transit_key_version,
)

__all__ = [
    "HashiCorpTransitKmsClient",
    "_encode_context",
    "_validate_key_id",
    "_validate_mount",
    "parse_transit_key_version",
]
