"""Unit tests for Step 19 Checkpoint 4.7 Compliance Controls."""

from __future__ import annotations

import inspect
import uuid

import pytest

from trust.modules.privacy_compliance.controls import (
    VALID_CONTROL_STATUSES,
    update_control,
    validate_control_fields,
)
from trust.shared.errors import ValidationFailed


def test_validate_control_fields_and_statuses() -> None:
    uid = uuid.uuid4()
    cleaned = validate_control_fields(
        control_code="GDPR-30.1",
        framework="GDPR",
        title="Maintain Records of Processing",
        description="Maintain RoPA for all personal data processing activities",
        owner_user_id=uid,
        status="in_progress",
    )
    assert cleaned["control_code"] == "GDPR-30.1"
    assert cleaned["owner_user_id"] == uid
    assert (
        frozenset({"not_started", "in_progress", "implemented", "needs_review"})
        == VALID_CONTROL_STATUSES
    )

    for override in (
        {"control_code": "   "},
        {"framework": ""},
        {"title": "  "},
        {"description": ""},
        {"status": "verified"},
        {"owner_user_id": "not-a-uuid"},
    ):
        base: dict[str, object] = {
            "control_code": "SOC2-CC6.1",
            "framework": "SOC2",
            "title": "Logical Access",
            "description": "Restrict access",
        }
        base.update(override)
        with pytest.raises(ValidationFailed):
            validate_control_fields(**base)  # type: ignore[arg-type]


def test_update_control_immutable_fields_not_in_signature() -> None:
    sig = inspect.signature(update_control)
    for immutable in ("control_code", "tenant_id", "created_by", "created_at"):
        assert immutable not in sig.parameters
