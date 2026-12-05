"""Shared leaf ports and PII-free DTOs for Privacy & Compliance coordination."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from trust.shared.errors import ValidationFailed

PRIVACY_HOLD_RETENTION_LOCK_SUFFIX = ":privacy_hold_retention"

OWNER_MODULES: frozenset[str] = frozenset({"vendors", "contracts", "forms", "documents"})
LEGAL_HOLD_SCOPE_MODULES: frozenset[str] = OWNER_MODULES | {"all"}
DELETION_ASSESSMENT_STATUSES: frozenset[str] = frozenset(
    {
        "planned",
        "dry_run_completed",
        "blocked_by_hold",
        "conflict_manual_review",
        "stale",
        "awaiting_owner_consumer",
    }
)

_OPAQUE_REF_RE = re.compile(r"^[A-Za-z0-9._:@-]{1,180}$")


def canonical_privacy_lock_key(tenant_id: uuid.UUID) -> str:
    """Return the canonical advisory lock string for pg_advisory_xact_lock(hashtext(...))."""
    return f"{tenant_id}{PRIVACY_HOLD_RETENTION_LOCK_SUFFIX}"


def parse_subject_ref(subject_ref: str) -> tuple[str, str]:
    """Parse `<module>:<uuid>`, `vendor:<uuid>`, or `subject:<opaque_ref>`; raise 422 otherwise."""
    if not isinstance(subject_ref, str) or not subject_ref or subject_ref.strip() != subject_ref:
        raise ValidationFailed("subject_ref must be a non-empty trimmed string")
    if ":" not in subject_ref:
        raise ValidationFailed("subject_ref must use '<prefix>:<identifier>' syntax")
    prefix, value = subject_ref.split(":", 1)
    if not value:
        raise ValidationFailed("subject_ref identifier cannot be empty")
    if prefix in OWNER_MODULES or prefix == "vendor":
        try:
            parsed = uuid.UUID(value)
        except ValueError as exc:
            raise ValidationFailed(f"subject_ref '{prefix}:<uuid>' requires a valid UUID") from exc
        if str(parsed) != value.lower():
            raise ValidationFailed(
                f"subject_ref '{prefix}:<uuid>' must use canonical hyphenated UUID format"
            )
        return prefix, str(parsed)
    if prefix == "subject":
        if not _OPAQUE_REF_RE.fullmatch(value):
            raise ValidationFailed("subject_ref 'subject:<opaque_ref>' contains invalid characters")
        return prefix, value
    raise ValidationFailed(f"Unsupported subject_ref prefix: {prefix}")


@dataclass(frozen=True)
class LegalHoldStatus:
    """PII-free result of a LegalHoldPort.has_active_hold check."""

    blocked: bool
    hold_ids: tuple[uuid.UUID, ...]
    reason_codes: tuple[str, ...]


@dataclass(frozen=True)
class RetentionCandidateRef:
    """Opaque, PII-free reference to a retention-eligible owner record."""

    module: str
    kind: str
    record_id: uuid.UUID


@dataclass(frozen=True)
class RetentionEligibilityAssessment:
    """PII-free dry-run retention eligibility result from an owner module adapter."""

    scope_module: str
    rule_id: uuid.UUID
    anchor_event: str
    as_of: datetime
    candidate_count: int | None
    candidates: tuple[RetentionCandidateRef, ...]
    status: str
    reason_code: str | None = None


@dataclass(frozen=True)
class DeletionPlanResult:
    """PII-free dry-run deletion plan result."""

    assessment_id: uuid.UUID | None
    scope_module: str
    status: str
    hold_blocked: bool
    blocking_hold_ids: tuple[uuid.UUID, ...]
    conflict_rule_ids: tuple[uuid.UUID, ...]
    summary: dict[str, Any]


@dataclass(frozen=True)
class DeletionExecutionResult:
    """Future-only execution result DTO (unwired in Step 19)."""

    execution_id: uuid.UUID
    scope_module: str
    status: str
    processed_count: int


class LegalHoldPort(Protocol):
    """Synchronous legal-hold check contract executed inside a caller-owned transaction.

    Preconditions (mandatory):
    1. Caller owns an active PostgreSQL `tenant_session` transaction (`app.tenant_id` set).
    2. Caller acquired `pg_advisory_xact_lock(hashtext(tenant_id::text || ':privacy_hold_retention'))`
       before invoking `has_active_hold`.
    3. Implementation locks matching active `legal_hold` rows in ascending `id` order (`FOR UPDATE`)
       and returns PII-free `LegalHoldStatus` (`hold_ids` and bounded `reason_codes` only).
    """

    def has_active_hold(
        self,
        session: Any,
        tenant_id: uuid.UUID,
        *,
        subject_module: str,
        subject_id: uuid.UUID | None = None,
        subject_ref: str | None = None,
    ) -> LegalHoldStatus: ...


class RetentionEligibilityPort(Protocol):
    """Dry-run retention eligibility contract for owner modules (Vendors/Contracts/Forms/Documents)."""

    def assess_eligibility(
        self,
        session: Any,
        tenant_id: uuid.UUID,
        *,
        rule_id: uuid.UUID,
        anchor_event: str,
        as_of: datetime,
        subject_id: uuid.UUID | None = None,
        subject_ref: str | None = None,
    ) -> RetentionEligibilityAssessment: ...


class DeletionPlanPort(Protocol):
    """Dry-run deletion planning contract checking LegalHoldPort in the same transaction."""

    def build_deletion_plan(
        self,
        session: Any,
        tenant_id: uuid.UUID,
        *,
        scope_module: str,
        subject_ref: str,
        hold_port: LegalHoldPort,
        idempotency_key: str | None = None,
    ) -> DeletionPlanResult: ...


class DeletionExecutionPort(Protocol):
    """Future-only deletion execution contract; intentionally unwired in Step 19."""

    def execute_deletion_plan(
        self,
        session: Any,
        tenant_id: uuid.UUID,
        *,
        plan_id: uuid.UUID,
        hold_port: LegalHoldPort,
    ) -> DeletionExecutionResult: ...
