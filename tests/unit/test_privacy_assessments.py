"""Unit tests for Step 19 Checkpoint 4.4 Retention Assessments."""

from __future__ import annotations

import uuid
from dataclasses import dataclass

import pytest
from trust.modules.privacy_compliance.assessments import (
    _validate_assessment_target,
    resolve_retention_rules,
)
from trust.modules.privacy_compliance.errors import RetentionAnchorUnavailable
from trust.shared.errors import ValidationFailed


@dataclass
class _RuleStub:
    id: uuid.UUID
    priority: int
    retention_days: int
    action: str


def test_resolve_retention_rules_priority_days_and_conflict() -> None:
    assert resolve_retention_rules([]) == (None, [])

    r_low = _RuleStub(
        id=uuid.uuid4(), priority=50, retention_days=365, action="archive"
    )
    r_high = _RuleStub(
        id=uuid.uuid4(), priority=100, retention_days=90, action="delete"
    )
    winner, conflicts = resolve_retention_rules([r_low, r_high])  # type: ignore[list-item]
    assert winner is r_high
    assert conflicts == []

    # Equal priority -> longest retention_days wins.
    r_short = _RuleStub(
        id=uuid.uuid4(), priority=100, retention_days=90, action="delete"
    )
    r_long = _RuleStub(
        id=uuid.uuid4(), priority=100, retention_days=365, action="archive"
    )
    winner, conflicts = resolve_retention_rules([r_short, r_long])  # type: ignore[list-item]
    assert winner is r_long
    assert conflicts == []

    # Equal priority and equal retention_days with conflicting actions -> manual review.
    r_del = _RuleStub(
        id=uuid.uuid4(), priority=100, retention_days=365, action="delete"
    )
    r_arch = _RuleStub(
        id=uuid.uuid4(), priority=100, retention_days=365, action="archive"
    )
    winner, conflicts = resolve_retention_rules([r_del, r_arch])  # type: ignore[list-item]
    assert winner is None
    assert {c.id for c in conflicts} == {r_del.id, r_arch.id}


def test_validate_assessment_target_grammar_and_failures() -> None:
    vid = uuid.uuid4()
    rid = uuid.uuid4()

    # subject:<opaque_ref> is unsupported in Step 19 -> RetentionAnchorUnavailable (422).
    with pytest.raises(RetentionAnchorUnavailable):
        _validate_assessment_target(
            scope_module="all",
            subject_ref="subject:alice-123",
            subject_id=None,
            retention_rule_id=rid,
            data_class=None,
        )

    # Vault is excluded.
    with pytest.raises(ValidationFailed):
        _validate_assessment_target(
            scope_module="vault",
            subject_ref="*",
            subject_id=None,
            retention_rule_id=rid,
            data_class=None,
        )
    with pytest.raises(ValidationFailed):
        _validate_assessment_target(
            scope_module="all",
            subject_ref=f"vault:{vid}",
            subject_id=None,
            retention_rule_id=rid,
            data_class=None,
        )

    # Module-qualified ref under scope_module='all' targets only that module.
    assert _validate_assessment_target(
        scope_module="all",
        subject_ref=f"forms:{vid}",
        subject_id=None,
        retention_rule_id=rid,
        data_class=None,
    ) == ("all", f"forms:{vid}", vid, ["forms"])

    # vendor:<uuid> under scope_module='all' targets all 4 approved owner modules.
    assert _validate_assessment_target(
        scope_module="all",
        subject_ref=f"vendor:{vid}",
        subject_id=None,
        retention_rule_id=rid,
        data_class=None,
    ) == ("all", f"vendor:{vid}", None, ["vendors", "contracts", "forms", "documents"])

    # Rule-wide '*' requires retention_rule_id or data_class and subject_id=None.
    with pytest.raises(ValidationFailed):
        _validate_assessment_target(
            scope_module="all",
            subject_ref="*",
            subject_id=None,
            retention_rule_id=None,
            data_class=None,
        )
    with pytest.raises(ValidationFailed):
        _validate_assessment_target(
            scope_module="all",
            subject_ref="*",
            subject_id=vid,
            retention_rule_id=rid,
            data_class=None,
        )
    assert _validate_assessment_target(
        scope_module="all",
        subject_ref="*",
        subject_id=None,
        retention_rule_id=rid,
        data_class=None,
    ) == ("all", "*", None, ["vendors", "contracts", "forms", "documents"])
