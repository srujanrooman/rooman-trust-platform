"""Unit tests for Step 19 Checkpoint 4.3 Legal Holds validation and LegalHoldPort."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from trust.modules.privacy_compliance.holds import (
    SqlAlchemyLegalHoldPort,
    _assessment_matches_hold,
    _validate_hold_scope,
)
from trust.shared.errors import ValidationFailed


class _FakeScalarResult:
    def __init__(self, value: Any) -> None:
        self._value = value

    def scalar_one_or_none(self) -> Any:
        return self._value


class _FakePortSession:
    def __init__(self, app_tenant_id: str | None) -> None:
        self._app_tenant_id = app_tenant_id

    def execute(self, *_args: Any, **_kwargs: Any) -> _FakeScalarResult:
        return _FakeScalarResult(self._app_tenant_id)


def test_validate_hold_scope_rules() -> None:
    sid = uuid.uuid4()

    # Valid combinations: tenant-wide, module-wide, ID-scoped, reference-scoped.
    assert _validate_hold_scope("all", None, None) == ("all", None, None)
    assert _validate_hold_scope("vendors", None, None) == ("vendors", None, None)
    assert _validate_hold_scope("contracts", sid, None) == ("contracts", sid, None)
    assert _validate_hold_scope("all", None, f"vendor:{sid}") == (
        "all",
        None,
        f"vendor:{sid}",
    )
    assert _validate_hold_scope("forms", None, f"forms:{sid}") == (
        "forms",
        None,
        f"forms:{sid}",
    )
    assert _validate_hold_scope("all", None, "subject:emp-42") == (
        "all",
        None,
        "subject:emp-42",
    )

    # Invalid combinations must raise ValidationFailed (422).
    with pytest.raises(ValidationFailed):
        _validate_hold_scope("vault", None, None)
    with pytest.raises(ValidationFailed):
        _validate_hold_scope("all", sid, None)
    with pytest.raises(ValidationFailed):
        _validate_hold_scope("vendors", sid, f"vendors:{sid}")
    with pytest.raises(ValidationFailed):
        _validate_hold_scope("vendors", None, "   ")
    with pytest.raises(ValidationFailed):
        _validate_hold_scope("vendors", None, f"contracts:{sid}")
    with pytest.raises(ValidationFailed):
        _validate_hold_scope("documents", None, f"vault:{sid}")


def test_legal_hold_port_input_and_consistency_validation() -> None:
    tid = uuid.uuid4()
    sid = uuid.uuid4()
    other_id = uuid.uuid4()
    port = SqlAlchemyLegalHoldPort()
    session = _FakePortSession(str(tid))

    # Mismatched or missing app.tenant_id.
    with pytest.raises(ValidationFailed):
        port.has_active_hold(
            _FakePortSession(None),  # type: ignore[arg-type]
            tid,
            subject_module="vendors",
            subject_id=sid,
        )
    with pytest.raises(ValidationFailed):
        port.has_active_hold(
            _FakePortSession(str(uuid.uuid4())),  # type: ignore[arg-type]
            tid,
            subject_module="vendors",
            subject_id=sid,
        )

    # Unsupported subject_module ('all' or 'vault') and missing identifiers.
    with pytest.raises(ValidationFailed):
        port.has_active_hold(session, tid, subject_module="all", subject_id=sid)  # type: ignore[arg-type]
    with pytest.raises(ValidationFailed):
        port.has_active_hold(session, tid, subject_module="vault", subject_id=sid)  # type: ignore[arg-type]
    with pytest.raises(ValidationFailed):
        port.has_active_hold(session, tid, subject_module="vendors")  # type: ignore[arg-type]

    # <module>:<uuid> mismatch against subject_module or subject_id.
    with pytest.raises(ValidationFailed):
        port.has_active_hold(
            session,  # type: ignore[arg-type]
            tid,
            subject_module="vendors",
            subject_ref=f"contracts:{sid}",
        )
    with pytest.raises(ValidationFailed):
        port.has_active_hold(
            session,  # type: ignore[arg-type]
            tid,
            subject_module="vendors",
            subject_id=sid,
            subject_ref=f"vendors:{other_id}",
        )

    # vendor:<uuid> + subject_id consistency rules.
    with pytest.raises(ValidationFailed):
        port.has_active_hold(
            session,  # type: ignore[arg-type]
            tid,
            subject_module="vendors",
            subject_id=sid,
            subject_ref=f"vendor:{other_id}",
        )
    with pytest.raises(ValidationFailed):
        port.has_active_hold(
            session,  # type: ignore[arg-type]
            tid,
            subject_module="documents",
            subject_id=sid,
            subject_ref=f"vendor:{sid}",
        )
    with pytest.raises(ValidationFailed):
        port.has_active_hold(
            session,  # type: ignore[arg-type]
            tid,
            subject_module="contracts",
            subject_id=sid,
            subject_ref=f"vendor:{sid}",
        )

    # subject:<opaque_ref> + subject_id is unsupported in Step 19.
    with pytest.raises(ValidationFailed):
        port.has_active_hold(
            session,  # type: ignore[arg-type]
            tid,
            subject_module="forms",
            subject_id=sid,
            subject_ref="subject:alice-123",
        )


class _AssessmentStub:
    def __init__(
        self,
        *,
        scope_module: str,
        subject_id: uuid.UUID | None,
        subject_ref: str,
    ) -> None:
        self.scope_module = scope_module
        self.subject_id = subject_id
        self.subject_ref = subject_ref


class _HoldStub:
    def __init__(
        self,
        *,
        scope_module: str,
        scope_subject_id: uuid.UUID | None = None,
        scope_subject_ref: str | None = None,
    ) -> None:
        self.scope_module = scope_module
        self.scope_subject_id = scope_subject_id
        self.scope_subject_ref = scope_subject_ref


def test_assessment_matches_hold_scopes() -> None:
    vid = uuid.uuid4()
    other_vid = uuid.uuid4()

    vendors_id_hold = _HoldStub(scope_module="vendors", scope_subject_id=vid)

    # All-scope assessment with canonical module-qualified ref matches Vendors ID-scoped hold.
    assert _assessment_matches_hold(
        _AssessmentStub(
            scope_module="all", subject_id=None, subject_ref=f"vendors:{vid}"
        ),  # type: ignore[arg-type]
        vendors_id_hold,  # type: ignore[arg-type]
    )
    # Different UUID or different module-qualified ref must NOT match.
    assert not _assessment_matches_hold(
        _AssessmentStub(
            scope_module="all", subject_id=None, subject_ref=f"vendors:{other_vid}"
        ),  # type: ignore[arg-type]
        vendors_id_hold,  # type: ignore[arg-type]
    )
    assert not _assessment_matches_hold(
        _AssessmentStub(
            scope_module="all", subject_id=None, subject_ref=f"contracts:{vid}"
        ),  # type: ignore[arg-type]
        vendors_id_hold,  # type: ignore[arg-type]
    )

    # Existing tenant-wide, module-wide, ID-scoped, and reference-scoped behavior preserved.
    assert _assessment_matches_hold(
        _AssessmentStub(
            scope_module="vendors", subject_id=vid, subject_ref=f"vendors:{vid}"
        ),  # type: ignore[arg-type]
        vendors_id_hold,  # type: ignore[arg-type]
    )
    assert not _assessment_matches_hold(
        _AssessmentStub(
            scope_module="contracts", subject_id=vid, subject_ref=f"contracts:{vid}"
        ),  # type: ignore[arg-type]
        vendors_id_hold,  # type: ignore[arg-type]
    )
    assert _assessment_matches_hold(
        _AssessmentStub(
            scope_module="forms", subject_id=vid, subject_ref=f"forms:{vid}"
        ),  # type: ignore[arg-type]
        _HoldStub(scope_module="all"),  # type: ignore[arg-type]
    )
    assert _assessment_matches_hold(
        _AssessmentStub(
            scope_module="forms", subject_id=vid, subject_ref=f"forms:{vid}"
        ),  # type: ignore[arg-type]
        _HoldStub(scope_module="forms"),  # type: ignore[arg-type]
    )
    assert _assessment_matches_hold(
        _AssessmentStub(
            scope_module="all", subject_id=None, subject_ref=f"vendor:{vid}"
        ),  # type: ignore[arg-type]
        _HoldStub(scope_module="all", scope_subject_ref=f"vendor:{vid}"),  # type: ignore[arg-type]
    )
    assert not _assessment_matches_hold(
        _AssessmentStub(
            scope_module="all", subject_id=None, subject_ref=f"vendor:{other_vid}"
        ),  # type: ignore[arg-type]
        _HoldStub(scope_module="all", scope_subject_ref=f"vendor:{vid}"),  # type: ignore[arg-type]
    )
