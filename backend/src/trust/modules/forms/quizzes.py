"""Quiz scoring, attempt limits, and answer-key protection for Rooman Trust Forms."""

from __future__ import annotations

import copy
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trust.modules.forms._common import check_perm, now_utc, scope_form
from trust.modules.forms.models import Form, FormQuizAttempt, FormSubmission, FormVersion
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict


def strip_quiz_secrets(schema: dict[str, Any]) -> dict[str, Any]:
    """Return a deep copy of schema with quiz answer keys removed for respondents."""
    clean = copy.deepcopy(schema)
    for sec in clean.get("sections", []):
        if not isinstance(sec, dict):
            continue
        for field in sec.get("fields", []):
            if isinstance(field, dict) and isinstance(field.get("quiz"), dict):
                q = dict(field["quiz"])
                q.pop("correct_answer", None)
                q.pop("correct_answers", None)
                field["quiz"] = q
    return clean


def _answers_match(expected: Any, actual: Any) -> bool:
    if expected is None or actual is None:
        return False
    if isinstance(expected, list):
        if not isinstance(actual, list):
            return False
        return sorted(str(x).strip().lower() for x in expected) == sorted(
            str(x).strip().lower() for x in actual
        )
    if isinstance(expected, bool):
        return isinstance(actual, bool) and expected == actual
    if isinstance(expected, (int, float)) and not isinstance(expected, bool):
        try:
            return float(expected) == float(actual)
        except (TypeError, ValueError):
            return False
    return str(expected).strip().lower() == str(actual).strip().lower()


def grade_quiz_submission(
    db: Session,
    form: Form,
    version: FormVersion,
    sub: FormSubmission,
    *,
    actor_id: uuid.UUID | None = None,
) -> FormQuizAttempt | None:
    quiz_cfg = (form.settings or {}).get("quiz") or {}
    if not quiz_cfg.get("enabled"):
        return None

    max_attempts = quiz_cfg.get("max_attempts")
    filters = [
        FormQuizAttempt.tenant_id == form.tenant_id,
        FormQuizAttempt.form_id == form.id,
    ]
    if sub.submitter_id is not None:
        filters.append(FormQuizAttempt.respondent_id == sub.submitter_id)
    elif sub.respondent_email:
        filters.append(FormQuizAttempt.respondent_email == sub.respondent_email)
    else:
        filters.append(FormQuizAttempt.submission_id == sub.id)

    prior_count = db.scalar(select(func.count()).select_from(FormQuizAttempt).where(*filters)) or 0
    if isinstance(max_attempts, int) and max_attempts > 0 and prior_count >= max_attempts:
        raise Conflict(f"quiz maximum attempts ({max_attempts}) reached")

    answers = sub.answers or {}
    total_score = 0.0
    max_score = 0.0
    breakdown: dict[str, Any] = {}

    for sec in (version.schema or {}).get("sections", []):
        for field in sec.get("fields", []):
            quiz_meta = field.get("quiz")
            if not isinstance(quiz_meta, dict):
                continue
            points = float(quiz_meta.get("points", 1.0))
            if points <= 0:
                continue
            max_score += points
            key = field["key"]
            expected = quiz_meta.get("correct_answer", quiz_meta.get("correct_answers"))
            actual = answers.get(key)
            correct = _answers_match(expected, actual)
            earned = points if correct else 0.0
            total_score += earned
            breakdown[key] = {"correct": correct, "earned": earned, "max": points}

    pct = round((total_score / max_score) * 100.0, 2) if max_score > 0 else 100.0
    threshold = float(quiz_cfg.get("pass_threshold_percent", 70.0))
    passed = pct >= threshold

    attempt = FormQuizAttempt(
        tenant_id=form.tenant_id,
        form_id=form.id,
        form_version_id=version.id,
        submission_id=sub.id,
        respondent_id=sub.submitter_id or actor_id,
        respondent_email=sub.respondent_email,
        attempt_no=prior_count + 1,
        score=total_score,
        max_score=max_score,
        percentage=pct,
        passed=passed,
        grading_breakdown=breakdown,
        started_at=sub.started_at,
        submitted_at=sub.submitted_at or now_utc(),
    )
    db.add(attempt)
    db.flush()
    return attempt


def serialize_quiz_attempt(
    attempt: FormQuizAttempt, *, include_breakdown: bool = False
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(attempt.id),
        "form_id": str(attempt.form_id),
        "submission_id": str(attempt.submission_id),
        "attempt_no": attempt.attempt_no,
        "score": float(attempt.score),
        "max_score": float(attempt.max_score),
        "percentage": float(attempt.percentage),
        "passed": attempt.passed,
        "submitted_at": attempt.submitted_at.isoformat(),
    }
    if include_breakdown:
        out["grading_breakdown"] = attempt.grading_breakdown
    return out


def list_quiz_attempts(
    ctx: PlatformContext, p: Principal, form_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        scope_form(db, p, form_id)
        rows = db.scalars(
            select(FormQuizAttempt)
            .where(FormQuizAttempt.form_id == form_id)
            .order_by(FormQuizAttempt.created_at.desc())
        ).all()
        return [serialize_quiz_attempt(r, include_breakdown=True) for r in rows]
