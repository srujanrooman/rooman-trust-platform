"""Step 16.5: Form submission lifecycle, validation, review decisions, and append-only history."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.modules.forms._common import (
    DEFAULT_PAGE_LIMIT,
    InvalidTransition,
    audit_event,
    check_perm,
    emit_event,
    is_external,
    normalize_pagination,
    now_utc,
    scope_form,
)
from trust.modules.forms.catalogue import SUBMISSION_STATUSES
from trust.modules.forms.models import (
    Form,
    FormAttachment,
    FormSubmission,
    FormSubmissionHistory,
)
from trust.modules.forms.schema import validate_submission_answers
from trust.modules.forms.service import get_published_version_for_submission
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, NotFound, ValidationFailed

REVIEW_DECISIONS = frozenset({"accepted", "rejected", "returned_for_changes"})
EDITABLE_SUBMISSION_STATUSES = frozenset({"draft", "returned_for_changes"})


def _submission_view(sub: FormSubmission) -> dict[str, Any]:
    return {
        "id": str(sub.id),
        "tenant_id": str(sub.tenant_id),
        "form_id": str(sub.form_id),
        "form_version_id": str(sub.form_version_id),
        "submitter_id": str(sub.submitter_id),
        "vendor_id": str(sub.vendor_id) if sub.vendor_id else None,
        "status": sub.status,
        "answers": sub.answers,
        "submitted_at": sub.submitted_at.isoformat() if sub.submitted_at else None,
        "decided_by": str(sub.decided_by) if sub.decided_by else None,
        "decided_at": sub.decided_at.isoformat() if sub.decided_at else None,
        "created_at": sub.created_at.isoformat(),
        "updated_at": sub.updated_at.isoformat(),
    }


def _history_view(h: FormSubmissionHistory) -> dict[str, Any]:
    return {
        "id": str(h.id),
        "submission_id": str(h.submission_id),
        "from_status": h.from_status,
        "to_status": h.to_status,
        "actor_id": str(h.actor_id),
        "actor_kind": h.actor_kind,
        "reason": h.reason,
        "created_at": h.created_at.isoformat(),
    }


def _record_history(
    s: Session,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    from_status: str | None,
    to_status: str,
    reason: str | None = None,
) -> None:
    s.add(
        FormSubmissionHistory(
            tenant_id=p.tenant_id,
            submission_id=submission_id,
            from_status=from_status,
            to_status=to_status,
            actor_id=p.user_id,
            actor_kind=p.kind,
            reason=reason,
        )
    )


def _check_read_perm(ctx: PlatformContext, p: Principal) -> None:
    if any(perm in p.permissions for perm in ("form.read", "form.review", "form.submit")):
        return
    check_perm(ctx, p, "form.read")


def _scope_submission_read(s: Session, p: Principal, submission_id: uuid.UUID) -> FormSubmission:
    sub = s.get(FormSubmission, submission_id)
    if sub is None:
        raise NotFound("submission not found")
    if is_external(p):
        if p.vendor_id is None or sub.vendor_id != p.vendor_id:
            raise NotFound("submission not found")
    elif (
        "form.read" not in p.permissions
        and "form.review" not in p.permissions
        and sub.submitter_id != p.user_id
    ):
        raise NotFound("submission not found")
    return sub


def _scope_submission_write(
    s: Session, p: Principal, submission_id: uuid.UUID, *, for_update: bool = False
) -> FormSubmission:
    stmt = select(FormSubmission).where(FormSubmission.id == submission_id)
    if for_update:
        stmt = stmt.with_for_update()
    sub = s.execute(stmt).scalar_one_or_none()
    if sub is None:
        raise NotFound("submission not found")
    if is_external(p):
        if p.vendor_id is None or sub.vendor_id != p.vendor_id:
            raise NotFound("submission not found")
    elif sub.submitter_id != p.user_id:
        raise Forbidden("only the submission owner can modify this draft")
    return sub


def create_submission(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    answers: dict[str, Any] | None = None,
    vendor_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Create a draft submission pinned to the form's current published immutable version."""
    check_perm(ctx, p, "form.submit")
    if answers is not None and not isinstance(answers, dict):
        raise ValidationFailed("answers must be an object")

    effective_vendor_id = vendor_id
    if is_external(p):
        if p.vendor_id is None:
            raise Forbidden("external user must be linked to a vendor")
        if vendor_id is not None and vendor_id != p.vendor_id:
            raise Forbidden("external user cannot submit for another vendor")
        effective_vendor_id = p.vendor_id

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = scope_form(s, p, form_id)
        if f.status != "published" or f.current_version_id is None:
            raise InvalidTransition("only published forms can receive submissions")
        ver = get_published_version_for_submission(s, f.id, f.current_version_id)

        sub = FormSubmission(
            tenant_id=p.tenant_id,
            form_id=f.id,
            form_version_id=ver.id,
            submitter_id=p.user_id,
            vendor_id=effective_vendor_id,
            status="draft",
            answers=dict(answers or {}),
        )
        s.add(sub)
        s.flush()
        _record_history(s, p, sub.id, from_status=None, to_status="draft")
        audit_event(
            s,
            p,
            "form.submission.created",
            "form_submission",
            sub.id,
            {"form_id": str(f.id), "form_version_id": str(ver.id)},
        )
        return _submission_view(sub)


def update_submission_draft(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    answers: dict[str, Any],
) -> dict[str, Any]:
    """Update draft or returned-for-changes answers without changing `form_version_id`."""
    check_perm(ctx, p, "form.submit")
    if not isinstance(answers, dict):
        raise ValidationFailed("answers must be an object")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = _scope_submission_write(s, p, submission_id, for_update=True)
        if sub.status not in EDITABLE_SUBMISSION_STATUSES:
            raise InvalidTransition(f"submission in status '{sub.status}' cannot be edited")
        sub.answers = dict(answers)
        sub.updated_at = now_utc()
        audit_event(s, p, "form.submission.draft_updated", "form_submission", sub.id)
        return _submission_view(sub)


def submit_submission(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    answers: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Validate answers against the pinned immutable version and transition to `submitted`."""
    check_perm(ctx, p, "form.submit")
    if answers is not None and not isinstance(answers, dict):
        raise ValidationFailed("answers must be an object")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = _scope_submission_write(s, p, submission_id, for_update=True)
        if sub.status not in EDITABLE_SUBMISSION_STATUSES:
            raise InvalidTransition(f"submission in status '{sub.status}' cannot be submitted")

        f = s.get(Form, sub.form_id)
        if f is None or f.status == "archived":
            raise InvalidTransition("archived forms cannot accept submissions")

        ver = get_published_version_for_submission(s, sub.form_id, sub.form_version_id)
        clean_fields = set(
            s.execute(
                select(FormAttachment.field_key).where(
                    FormAttachment.submission_id == sub.id,
                    FormAttachment.status == "released",
                )
            ).scalars()
        )
        raw_answers = answers if answers is not None else sub.answers
        cleaned = validate_submission_answers(ver.schema, raw_answers, attached_fields=clean_fields)

        prev_status = sub.status
        now = now_utc()
        sub.answers = cleaned
        sub.status = "submitted"
        sub.submitted_at = now
        sub.updated_at = now
        _record_history(s, p, sub.id, from_status=prev_status, to_status="submitted")
        audit_event(
            s,
            p,
            "form.submission.submitted",
            "form_submission",
            sub.id,
            {"form_id": str(sub.form_id), "form_version_id": str(sub.form_version_id)},
        )
        emit_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "form.submission.submitted",
            {
                "submission_id": str(sub.id),
                "form_id": str(sub.form_id),
                "form_version_id": str(sub.form_version_id),
                "submitter_id": str(sub.submitter_id),
                "vendor_id": str(sub.vendor_id) if sub.vendor_id else None,
            },
        )
        return _submission_view(sub)


def review_submission(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    decision: str,
    reason: str | None = None,
) -> dict[str, Any]:
    """Human-only review decision (`accepted`, `rejected`, or `returned_for_changes`)."""
    check_perm(ctx, p, "form.review")
    if p.kind != "human":
        raise Forbidden("form review requires a human actor", code="HUMAN_ONLY")
    if decision not in REVIEW_DECISIONS:
        raise ValidationFailed(f"decision must be one of: {', '.join(sorted(REVIEW_DECISIONS))}")
    clean_reason = reason.strip() if reason else None
    if decision in {"rejected", "returned_for_changes"} and not clean_reason:
        raise ValidationFailed("reason is required when returning or rejecting a submission")
    if clean_reason and len(clean_reason) > 1000:
        raise ValidationFailed("reason must be at most 1000 characters")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.execute(
            select(FormSubmission).where(FormSubmission.id == submission_id).with_for_update()
        ).scalar_one_or_none()
        if sub is None:
            raise NotFound("submission not found")
        if sub.status != "submitted":
            raise InvalidTransition(f"cannot review submission in status '{sub.status}'")
        if sub.submitter_id == p.user_id:
            raise Forbidden(
                "four-eyes policy: submitter cannot review their own submission",
                code="FOUR_EYES_REQUIRED",
            )

        now = now_utc()
        sub.status = decision
        sub.decided_by = p.user_id
        sub.decided_at = now
        sub.updated_at = now
        _record_history(
            s, p, sub.id, from_status="submitted", to_status=decision, reason=clean_reason
        )
        event_suffix = "returned" if decision == "returned_for_changes" else decision
        audit_event(
            s,
            p,
            f"form.submission.{event_suffix}",
            "form_submission",
            sub.id,
            {"reason": clean_reason},
        )
        emit_event(
            s,
            p.tenant_id,
            p.correlation_id,
            f"form.submission.{event_suffix}",
            {
                "submission_id": str(sub.id),
                "form_id": str(sub.form_id),
                "form_version_id": str(sub.form_version_id),
                "vendor_id": str(sub.vendor_id) if sub.vendor_id else None,
                "decision": decision,
            },
        )
        return _submission_view(sub)


def list_submissions(
    ctx: PlatformContext,
    p: Principal,
    *,
    form_id: uuid.UUID | None = None,
    status: str | None = None,
    vendor_id: uuid.UUID | None = None,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_read_perm(ctx, p)
    limit, offset = normalize_pagination(limit, offset)
    if status is not None and status not in SUBMISSION_STATUSES:
        raise ValidationFailed(f"invalid submission status '{status}'")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(FormSubmission).order_by(
            FormSubmission.created_at.desc(), FormSubmission.id.desc()
        )
        if is_external(p):
            if p.vendor_id is None:
                return []
            stmt = stmt.where(FormSubmission.vendor_id == p.vendor_id)
        elif "form.read" not in p.permissions and "form.review" not in p.permissions:
            stmt = stmt.where(FormSubmission.submitter_id == p.user_id)

        if form_id is not None:
            stmt = stmt.where(FormSubmission.form_id == form_id)
        if status is not None:
            stmt = stmt.where(FormSubmission.status == status)
        if vendor_id is not None and not is_external(p):
            stmt = stmt.where(FormSubmission.vendor_id == vendor_id)

        stmt = stmt.limit(limit).offset(offset)
        return [_submission_view(row) for row in s.execute(stmt).scalars()]


def get_submission(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
) -> dict[str, Any]:
    _check_read_perm(ctx, p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = _scope_submission_read(s, p, submission_id)
        history = s.execute(
            select(FormSubmissionHistory)
            .where(FormSubmissionHistory.submission_id == sub.id)
            .order_by(FormSubmissionHistory.created_at.asc(), FormSubmissionHistory.id.asc())
        ).scalars()
        out = _submission_view(sub)
        out["history"] = [_history_view(h) for h in history]
        return out
