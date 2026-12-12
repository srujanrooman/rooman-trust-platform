"""Forms retention and auditable deletion integrated with Privacy & Compliance LegalHold."""

from __future__ import annotations

import logging
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from trust.modules.forms._common import audit_event, check_perm, now_utc
from trust.modules.forms.models import FormAttachment, FormSubmission, FormSubmissionHistory
from trust.modules.privacy_compliance.models import LegalHold
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Forbidden, ValidationFailed

log = logging.getLogger("trust.forms.retention")


def assess_and_purge_form_submissions(
    ctx: PlatformContext,
    p: Principal,
    *,
    retention_days: int = 365,
    dry_run: bool = True,
    form_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Dry-run or execute retention purge on terminal FormSubmissions, honoring active LegalHolds."""
    check_perm(ctx, p, "form.build")
    if p.kind != "human":
        raise Forbidden("human principal required for retention purge")
    if retention_days < 0 or retention_days > 36500:
        raise ValidationFailed("retention_days must be between 0 and 36500")

    cutoff = now_utc() - timedelta(days=retention_days)
    matched = 0
    skipped_legal_hold = 0
    purged = 0
    eligible_ids: list[str] = []

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        active_holds = list(
            s.execute(
                select(LegalHold).where(
                    LegalHold.status == "active",
                    LegalHold.scope_module.in_(("all", "forms")),
                )
            ).scalars()
        )
        global_hold = any(
            h.scope_subject_id is None and h.scope_subject_ref is None for h in active_holds
        )
        held_ids = {h.scope_subject_id for h in active_holds if h.scope_subject_id is not None}
        held_refs = {h.scope_subject_ref for h in active_holds if h.scope_subject_ref}

        q = select(FormSubmission).where(
            FormSubmission.status.in_(("accepted", "rejected")),
            FormSubmission.retention_purged_at.is_(None),
        )
        if form_id is not None:
            q = q.where(FormSubmission.form_id == form_id)

        for sub in s.execute(q).scalars():
            ref_ts = sub.decided_at or sub.updated_at
            if ref_ts > cutoff:
                continue
            matched += 1
            if (
                global_hold
                or sub.id in held_ids
                or sub.form_id in held_ids
                or str(sub.id) in held_refs
                or str(sub.form_id) in held_refs
            ):
                skipped_legal_hold += 1
                continue

            eligible_ids.append(str(sub.id))
            if not dry_run:
                now = now_utc()
                sub.answers = {"_purged": True}
                sub.respondent_email = None
                sub.submission_metadata = {}
                sub.encrypted_fields = []
                sub.retention_purged_at = now
                sub.updated_at = now

                atts = list(
                    s.execute(
                        select(FormAttachment).where(FormAttachment.submission_id == sub.id)
                    ).scalars()
                )
                for att in atts:
                    try:
                        bucket = (
                            ctx.objects.released
                            if att.status == "released"
                            else ctx.objects.quarantine
                        )
                        ctx.objects.delete(bucket, att.storage_key)
                    except Exception:  # noqa: BLE001
                        log.warning("retention delete failed for attachment %s", att.id)
                    s.delete(att)

                s.add(
                    FormSubmissionHistory(
                        tenant_id=p.tenant_id,
                        submission_id=sub.id,
                        from_status=sub.status,
                        to_status=sub.status,
                        actor_id=p.user_id,
                        actor_kind=p.kind,
                        reason=f"Retention purge executed (>{retention_days}d)",
                    )
                )
                purged += 1

        if not dry_run and purged > 0:
            audit_event(
                s,
                p,
                "form.retention.purged",
                "form",
                form_id,
                {"purged": purged, "skipped_legal_hold": skipped_legal_hold},
            )

    return {
        "dry_run": dry_run,
        "retention_days": retention_days,
        "matched": matched,
        "skipped_legal_hold": skipped_legal_hold,
        "purged": purged,
        "eligible_ids": eligible_ids[:50],
    }
