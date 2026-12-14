"""Step 16.5: Form submission lifecycle, validation, review decisions, and append-only history."""

from __future__ import annotations

import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import String, cast, or_, select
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
from trust.modules.forms.crypto import decrypt_sensitive_answers, encrypt_sensitive_answers
from trust.modules.forms.models import (
    Form,
    FormApprovalStage,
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
        "submitter_id": str(sub.submitter_id) if sub.submitter_id else None,
        "vendor_id": str(sub.vendor_id) if sub.vendor_id else None,
        "is_anonymous": sub.is_anonymous,
        "respondent_email": sub.respondent_email,
        "assigned_to": str(sub.assigned_to) if sub.assigned_to else None,
        "current_stage_no": sub.current_stage_no,
        "status": sub.status,
        "answers": sub.answers,
        "started_at": sub.started_at.isoformat() if sub.started_at else None,
        "expires_at": sub.expires_at.isoformat() if sub.expires_at else None,
        "client_submission_id": sub.client_submission_id,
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
        "actor_id": str(h.actor_id) if h.actor_id else None,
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
    client_submission_id: str | None = None,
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

        clean_client_id = client_submission_id.strip()[:128] if client_submission_id else None
        if clean_client_id:
            dup = s.scalar(
                select(FormSubmission).where(
                    FormSubmission.form_id == f.id,
                    FormSubmission.client_submission_id == clean_client_id,
                )
            )
            if dup is not None:
                return _submission_view(dup)

        now = now_utc()
        timer_cfg = (f.settings or {}).get("timer") or {}
        expires_at = None
        if timer_cfg.get("enabled") and isinstance(timer_cfg.get("time_limit_minutes"), int):
            mins = max(1, min(int(timer_cfg["time_limit_minutes"]), 1440))
            expires_at = now + timedelta(minutes=mins)

        sub = FormSubmission(
            tenant_id=p.tenant_id,
            form_id=f.id,
            form_version_id=ver.id,
            submitter_id=p.user_id,
            vendor_id=effective_vendor_id,
            status="draft",
            answers=dict(answers or {}),
            started_at=now,
            expires_at=expires_at,
            client_submission_id=clean_client_id,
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
        if sub.expires_at is not None and now_utc() > sub.expires_at:
            raise InvalidTransition("submission time limit expired")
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
        if sub.expires_at is not None and now_utc() > sub.expires_at:
            raise InvalidTransition("submission time limit expired")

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
        enc_answers, enc_keys = encrypt_sensitive_answers(
            ctx.settings,
            tenant_id=p.tenant_id,
            submission_id=sub.id,
            schema=ver.schema,
            answers=cleaned,
        )

        prev_status = sub.status
        now = now_utc()
        sub.answers = enc_answers
        sub.encrypted_fields = enc_keys
        sub.status = "submitted"
        sub.submitted_at = now
        sub.updated_at = now

        # Initialize multi-level approval stages if configured on form.settings
        stage_defs = (f.settings or {}).get("approval_stages")
        if isinstance(stage_defs, list) and stage_defs:
            existing_stages = list(
                s.execute(
                    select(FormApprovalStage).where(FormApprovalStage.submission_id == sub.id)
                ).scalars()
            )
            if not existing_stages:
                for idx, st in enumerate(stage_defs, start=1):
                    s.add(
                        FormApprovalStage(
                            tenant_id=p.tenant_id,
                            submission_id=sub.id,
                            stage_no=idx,
                            stage_name=str(st.get("stage_name") or f"Stage {idx}")[:120],
                            required_role=str(st.get("required_role") or "compliance_officer")[:80],
                            status="pending",
                        )
                    )
                sub.current_stage_no = 1
            else:
                for st in existing_stages:
                    st.status = "pending"
                    st.decided_by = None
                    st.decided_at = None
                    st.comment = None
                sub.current_stage_no = 1

        from trust.modules.forms.quizzes import grade_quiz_submission, serialize_quiz_attempt

        quiz_attempt = grade_quiz_submission(s, f, ver, sub, actor_id=p.user_id)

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
                "submitter_id": str(sub.submitter_id) if sub.submitter_id else None,
                "vendor_id": str(sub.vendor_id) if sub.vendor_id else None,
            },
        )
        out = _submission_view(sub)
        if quiz_attempt is not None:
            show_results = bool(
                ((f.settings or {}).get("quiz") or {}).get("show_results_to_respondent", True)
            )
            out["quiz_result"] = (
                serialize_quiz_attempt(quiz_attempt, include_breakdown=False)
                if show_results
                else {"recorded": True}
            )
        form_id_val = f.id
        form_title_val = f.title
        settings_val = dict(f.settings or {})
        resp_email = sub.respondent_email

    from trust.modules.forms.enterprise import dispatch_form_webhooks, notify_submission_event

    notify_submission_event(
        ctx,
        tenant_id=p.tenant_id,
        form_id=form_id_val,
        form_title=form_title_val,
        submission_id=submission_id,
        event_type="form.submission.submitted",
        settings=settings_val,
        respondent_email=resp_email,
    )
    dispatch_form_webhooks(
        ctx,
        tenant_id=p.tenant_id,
        form_id=form_id_val,
        submission_id=submission_id,
        event_type="form.submission.submitted",
        payload={
            "submission_id": str(submission_id),
            "form_id": str(form_id_val),
            "answers": out["answers"],
        },
    )
    return out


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
        stages = list(
            s.execute(
                select(FormApprovalStage)
                .where(FormApprovalStage.submission_id == sub.id)
                .order_by(FormApprovalStage.stage_no.asc())
            ).scalars()
        )
        if stages:
            pending_stages = [st for st in stages if st.status == "pending"]
            if not pending_stages:
                raise InvalidTransition("no pending approval stages remain")
            active_stage = pending_stages[0]
            if active_stage.delegated_to_user_id and active_stage.delegated_to_user_id != p.user_id:
                raise Forbidden("this approval stage is delegated to another reviewer")
            if decision == "accepted":
                active_stage.status = "approved"
                active_stage.decided_by = p.user_id
                active_stage.decided_at = now
                active_stage.comment = clean_reason
                remaining = [st for st in stages if st.status == "pending"]
                if remaining:
                    sub.current_stage_no = remaining[0].stage_no
                    sub.updated_at = now
                    _record_history(
                        s,
                        p,
                        sub.id,
                        from_status="submitted",
                        to_status="submitted",
                        reason=f"Stage {active_stage.stage_no} ({active_stage.stage_name}) approved",
                    )
                    audit_event(
                        s,
                        p,
                        "form.submission.stage_approved",
                        "form_submission",
                        sub.id,
                        {"stage_no": active_stage.stage_no, "reason": clean_reason},
                    )
                    return _submission_view(sub)
            else:
                active_stage.status = "rejected" if decision == "rejected" else "returned"
                active_stage.decided_by = p.user_id
                active_stage.decided_at = now
                active_stage.comment = clean_reason
                sub.current_stage_no = None

        sub.status = decision
        sub.decided_by = p.user_id
        sub.decided_at = now
        sub.current_stage_no = None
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
        out = _submission_view(sub)
        f_obj = s.get(Form, sub.form_id)
        f_title = f_obj.title if f_obj else str(sub.form_id)
        f_settings = dict(f_obj.settings or {}) if f_obj else {}
        resp_email = sub.respondent_email

    from trust.modules.forms.enterprise import notify_submission_event

    notify_submission_event(
        ctx,
        tenant_id=p.tenant_id,
        form_id=uuid.UUID(out["form_id"]),
        form_title=f_title,
        submission_id=submission_id,
        event_type=f"form.submission.{event_suffix}",
        settings=f_settings,
        respondent_email=resp_email,
    )
    return out


def list_submissions(
    ctx: PlatformContext,
    p: Principal,
    *,
    form_id: uuid.UUID | None = None,
    status: str | None = None,
    vendor_id: uuid.UUID | None = None,
    assigned_to: uuid.UUID | None = None,
    q: str | None = None,
    sort_by: str = "created_at",
    sort_dir: str = "desc",
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_read_perm(ctx, p)
    limit, offset = normalize_pagination(limit, offset)
    if status is not None and status not in SUBMISSION_STATUSES:
        raise ValidationFailed(f"invalid submission status '{status}'")
    sort_col_map = {
        "created_at": FormSubmission.created_at,
        "submitted_at": FormSubmission.submitted_at,
        "status": FormSubmission.status,
    }
    sort_col = sort_col_map.get(sort_by, FormSubmission.created_at)
    order_expr = sort_col.asc() if sort_dir == "asc" else sort_col.desc()

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(FormSubmission).order_by(order_expr, FormSubmission.id.desc())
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
        if assigned_to is not None and not is_external(p):
            stmt = stmt.where(FormSubmission.assigned_to == assigned_to)
        if q and q.strip():
            pat = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    cast(FormSubmission.answers, String).ilike(pat),
                    FormSubmission.respondent_email.ilike(pat),
                    cast(FormSubmission.id, String).ilike(pat),
                )
            )

        stmt = stmt.limit(limit).offset(offset)
        rows = list(s.execute(stmt).scalars())
        out_items: list[dict[str, Any]] = []
        for row in rows:
            item = _submission_view(row)
            if row.encrypted_fields:
                item["answers"] = decrypt_sensitive_answers(
                    ctx.settings,
                    tenant_id=row.tenant_id,
                    submission_id=row.id,
                    answers=row.answers,
                )
            out_items.append(item)
        return out_items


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
        if sub.encrypted_fields:
            out["answers"] = decrypt_sensitive_answers(
                ctx.settings,
                tenant_id=sub.tenant_id,
                submission_id=sub.id,
                answers=sub.answers,
            )
        out["history"] = [_history_view(h) for h in history]
        stages = list(
            s.execute(
                select(FormApprovalStage)
                .where(FormApprovalStage.submission_id == sub.id)
                .order_by(FormApprovalStage.stage_no.asc())
            ).scalars()
        )
        out["approval_stages"] = [
            {
                "id": str(st.id),
                "stage_no": st.stage_no,
                "stage_name": st.stage_name,
                "required_role": st.required_role,
                "delegated_to_user_id": (
                    str(st.delegated_to_user_id) if st.delegated_to_user_id else None
                ),
                "status": st.status,
                "decided_by": str(st.decided_by) if st.decided_by else None,
                "decided_at": st.decided_at.isoformat() if st.decided_at else None,
                "comment": st.comment,
            }
            for st in stages
        ]
        return out
