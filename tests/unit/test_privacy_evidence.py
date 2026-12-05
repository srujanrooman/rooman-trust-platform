"""Unit tests for Step 19 Checkpoint 4.8.2 Evidence Management."""

from __future__ import annotations

import uuid

import pytest
from trust.modules.privacy_compliance.evidence import validate_external_evidence_ref
from trust.shared.errors import ValidationFailed


def test_validate_external_evidence_ref_rules() -> None:
    tid = uuid.uuid4()
    other_tid = uuid.uuid4()

    assert (
        validate_external_evidence_ref("https://compliance.example.com/report/1", tid)
        == "https://compliance.example.com/report/1"
    )
    assert (
        validate_external_evidence_ref(
            f"trust-object://{tid}/privacy/dsar/1/file.pdf", tid
        )
        == f"trust-object://{tid}/privacy/dsar/1/file.pdf"
    )

    for bad in (
        "",
        "   ",
        "vault://secrets/123",
        "s3://bucket/key",
        "file:///etc/passwd",
        "http://insecure.example.com/doc",
        "https:///missing-host/doc",
        "https://user:pass@example.com/doc",
        "https://user@example.com/doc",
        "https://example.com/with space",
        f"trust-object://{other_tid}/privacy/dsar/1/file.pdf",
        f"trust-object://{tid}/",
        f"trust-object://{tid}/../{other_tid}/secret.pdf",
        f"trust-object://{tid}/privacy/./secret.pdf",
        f"trust-object://{tid}/privacy\\secret.pdf",
        f"trust-object://{tid}/privacy/file.pdf?download=1",
        f"trust-object://{tid}/privacy/file.pdf#frag",
        f"trust-object://{tid}/privacy/with space.pdf",
        f"trust-object://{tid}/%2e%2e/{other_tid}/secret.pdf",
        f"trust-object://{tid}/%2E%2E/{other_tid}/secret.pdf",
        f"trust-object://{tid}/privacy/%2e%2e/secret.pdf",
        f"trust-object://{tid}/privacy%2fsecret.pdf",
        f"trust-object://{tid}/privacy%5csecret.pdf",
        f"trust-object://{tid}/privacy%5Csecret.pdf",
        f"trust-object://{tid}/%252e%252e/{other_tid}/secret.pdf",
        f"trust-object://user@{tid}/privacy/file.pdf",
        "arbitrary-string",
    ):
        with pytest.raises(ValidationFailed):
            validate_external_evidence_ref(bad, tid)
