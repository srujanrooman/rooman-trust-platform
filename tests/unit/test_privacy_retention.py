"""Unit tests for Step 19 Checkpoint 4.5 Retention Rule management."""

from __future__ import annotations

import inspect
import uuid
from dataclasses import dataclass

import pytest
from trust.modules.privacy_compliance.retention import (
    _assessment_affected_by_rule,
    activate_retention_rule,
    validate_retention_rule_inputs,
)
from trust.shared.errors import ValidationFailed


@dataclass
class _AssessmentStub:
    retention_rule_id: uuid.UUID | None
    conflict_rule_ids: list[str]
    scope_module: str


@dataclass
class _RuleStub:
    id: uuid.UUID
    module_scope: str


def test_validate_retention_rule_inputs_and_anchor_pairings() -> None:
    assert validate_retention_rule_inputs(
        rule_key="FORMS-1",
        module_scope="forms",
        data_class="submission_pii",
        anchor_event="submission_decided",
        retention_days=365,
        action="delete",
        priority=100,
    ) == (
        "FORMS-1",
        "forms",
        "submission_pii",
        "submission_decided",
        365,
        "delete",
        100,
    )

    # Invalid module_scope (e.g. vault) or mismatched anchor_event.
    for kwargs in (
        {"module_scope": "vault", "anchor_event": "owner_adapter_lifecycle"},
        {"module_scope": "forms", "anchor_event": "vendor_decided"},
        {"module_scope": "vendors", "anchor_event": "submission_decided"},
        {"module_scope": "all", "anchor_event": "vendor_decided"},
        {"retention_days": 0},
        {"retention_days": -5},
        {"retention_days": True},
        {"action": "purge"},
        {"priority": -1},
        {"priority": False},
        {"rule_key": "   "},
        {"data_class": ""},
    ):
        base = {
            "rule_key": "R1",
            "module_scope": "forms",
            "data_class": "pii",
            "anchor_event": "submission_decided",
            "retention_days": 30,
            "action": "archive",
            "priority": 100,
        }
        base.update(kwargs)
        with pytest.raises(ValidationFailed):
            validate_retention_rule_inputs(**base)  # type: ignore[arg-type]


def test_activate_retention_rule_does_not_accept_effective_from() -> None:
    sig = inspect.signature(activate_retention_rule)
    assert "effective_from" not in sig.parameters


def test_assessment_affected_by_rule_predicates() -> None:
    r1 = _RuleStub(id=uuid.uuid4(), module_scope="forms")
    r_all = _RuleStub(id=uuid.uuid4(), module_scope="all")
    other_id = uuid.uuid4()

    # Direct retention_rule_id or conflict_rule_ids match.
    assert _assessment_affected_by_rule(
        _AssessmentStub(
            retention_rule_id=r1.id, conflict_rule_ids=[], scope_module="forms"
        ),  # type: ignore[arg-type]
        r1,  # type: ignore[arg-type]
    )
    assert _assessment_affected_by_rule(
        _AssessmentStub(
            retention_rule_id=None,
            conflict_rule_ids=[str(r1.id)],
            scope_module="vendors",
        ),  # type: ignore[arg-type]
        r1,  # type: ignore[arg-type]
    )
    assert not _assessment_affected_by_rule(
        _AssessmentStub(
            retention_rule_id=other_id, conflict_rule_ids=[], scope_module="forms"
        ),  # type: ignore[arg-type]
        r1,  # type: ignore[arg-type]
    )

    # Unanchored (retention_rule_id=None) scope matching.
    assert _assessment_affected_by_rule(
        _AssessmentStub(
            retention_rule_id=None, conflict_rule_ids=[], scope_module="all"
        ),  # type: ignore[arg-type]
        r1,  # type: ignore[arg-type]
    )
    assert _assessment_affected_by_rule(
        _AssessmentStub(
            retention_rule_id=None, conflict_rule_ids=[], scope_module="vendors"
        ),  # type: ignore[arg-type]
        r_all,  # type: ignore[arg-type]
    )
    assert not _assessment_affected_by_rule(
        _AssessmentStub(
            retention_rule_id=None, conflict_rule_ids=[], scope_module="vendors"
        ),  # type: ignore[arg-type]
        r1,  # type: ignore[arg-type]
    )
