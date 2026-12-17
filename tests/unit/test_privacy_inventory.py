"""Unit tests for Step 19 Checkpoint 4.6 Processing Inventory."""

from __future__ import annotations

import inspect

import pytest

from trust.modules.privacy_compliance.inventory import (
    _ALLOWED_TRANSITIONS,
    update_processing_record,
    validate_processing_record_fields,
)
from trust.shared.errors import ValidationFailed


def test_validate_processing_record_fields_accepts_valid_and_rejects_invalid() -> None:
    cleaned = validate_processing_record_fields(
        record_key="ROPA-001",
        name="Vendor Onboarding Processing",
        purpose="Evaluate and onboard third-party vendors",
        lawful_basis="contract",
        data_categories=["contact_details", "tax_id"],
        data_subjects=["vendor_contacts"],
        data_classification="confidential",
        owner_department="Procurement",
        status="draft",
        cloud_ai_eligible=False,
        cross_border_transfer=True,
        transfer_safeguards="Standard Contractual Clauses",
    )
    assert cleaned["record_key"] == "ROPA-001"
    assert cleaned["data_categories"] == ["contact_details", "tax_id"]
    assert cleaned["cross_border_transfer"] is True

    invalid_cases: list[dict[str, object]] = [
        {"record_key": "   "},
        {"name": ""},
        {"purpose": "   "},
        {"lawful_basis": "magic"},
        {"data_classification": "top_secret"},
        {"status": "archived"},
        {"owner_department": ""},
        {"data_categories": []},
        {"data_categories": ["  "]},
        {"data_subjects": []},
        {"cloud_ai_eligible": "yes"},
        {"cross_border_transfer": 1},
    ]
    for override in invalid_cases:
        base: dict[str, object] = {
            "record_key": "ROPA-001",
            "name": "Vendor Processing",
            "purpose": "Vendor due diligence",
            "lawful_basis": "contract",
            "data_categories": ["contact"],
            "data_subjects": ["vendors"],
            "data_classification": "internal",
            "owner_department": "Legal",
        }
        base.update(override)
        with pytest.raises(ValidationFailed):
            validate_processing_record_fields(**base)  # type: ignore[arg-type]


def test_processing_record_transitions_and_immutable_signature() -> None:
    assert "active" in _ALLOWED_TRANSITIONS["draft"]
    assert "retired" in _ALLOWED_TRANSITIONS["draft"]
    assert "retired" in _ALLOWED_TRANSITIONS["active"]
    assert "draft" not in _ALLOWED_TRANSITIONS["active"]
    assert _ALLOWED_TRANSITIONS["retired"] == frozenset()

    sig = inspect.signature(update_processing_record)
    for immutable in ("record_key", "tenant_id", "created_by", "created_at"):
        assert immutable not in sig.parameters
