"""Unit tests for Step 19 Checkpoint 4.9 DSAR management."""

from __future__ import annotations

import pytest

from trust.modules.privacy_compliance.dsar import validate_fulfilment_scope
from trust.shared.errors import ValidationFailed


def test_validate_fulfilment_scope_rules() -> None:
    valid = {
        "mode": "manual_documented",
        "modules_covered": ["vendors", "forms"],
        "actions_recorded": [
            {
                "module": "vendors",
                "action_taken": "anonymized_contact",
                "record_count": 1,
                "manual_ticket_ref": "PRIV-101",
            }
        ],
        "hold_checked": True,
        "blocking_hold_ids": [],
    }
    cleaned = validate_fulfilment_scope(valid)
    assert cleaned["mode"] == "manual_documented"
    assert cleaned["modules_covered"] == ["vendors", "forms"]
    assert cleaned["hold_checked"] is True

    invalid_cases: list[object] = [
        "not-a-dict",
        {**valid, "mode": "automated"},
        {**valid, "modules_covered": []},
        {**valid, "modules_covered": ["vault"]},
        {**valid, "actions_recorded": []},
        {
            **valid,
            "actions_recorded": [
                {
                    "module": "vault",
                    "action_taken": "x",
                    "record_count": 0,
                    "manual_ticket_ref": "T-1",
                }
            ],
        },
        {
            **valid,
            "actions_recorded": [
                {
                    "module": "forms",
                    "action_taken": "x",
                    "record_count": True,
                    "manual_ticket_ref": "T-1",
                }
            ],
        },
        {
            **valid,
            "actions_recorded": [
                {
                    "module": "forms",
                    "action_taken": "x",
                    "record_count": -1,
                    "manual_ticket_ref": "T-1",
                }
            ],
        },
        {
            **valid,
            "actions_recorded": [
                {
                    "module": "forms",
                    "action_taken": "x",
                    "record_count": 1,
                    "manual_ticket_ref": "  ",
                }
            ],
        },
        {**valid, "hold_checked": False},
    ]
    for bad in invalid_cases:
        with pytest.raises(ValidationFailed):
            validate_fulfilment_scope(bad)
