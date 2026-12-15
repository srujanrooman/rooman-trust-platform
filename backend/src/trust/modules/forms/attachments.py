"""Step 16.6: Form submission attachment upload, quarantine, scanning, and secure retrieval."""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trust.modules.forms._common import (
    DEFAULT_PAGE_LIMIT,
    InvalidTransition,
    audit_event,
    check_perm,
    is_external,
    normalize_pagination,
    now_utc,
    scope_form,
)
from trust.modules.forms.models import FormAttachment, FormSubmission
from trust.modules.forms.service import get_published_version_for_submission
from trust.modules.forms.submissions import EDITABLE_SUBMISSION_STATUSES
from trust.platform.audit.models import AuditEvent
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed
from trust.shared.files import (
    Scanner,
    ScanVerdict,
    SignatureScanner,
    safe_filename,
    scanner_for,
    validate_upload,
)
from trust.shared.outbox import OutboxEvent
from trust.shared.storage import tenant_key

MAX_ATTACHMENTS_PER_SUBMISSION = 25
MAX_ATTACHMENT_SCAN_RETRIES = 5
DEFAULT_QUARANTINE_AGE_MINUTES = 60
MAX_QUARANTINE_LIST_LIMIT = 100

logger = logging.getLogger(__name__)
SCANNER: Scanner = SignatureScanner()


def _attachment_view(att: FormAttachment) -> dict[str, Any]:
    # Never expose internal object-store bucket/key paths in external-facing payloads.
    return {
        "id": str(att.id),
        "submission_id": str(att.submission_id),
        "field_key": att.field_key,
        "filename": att.filename,
        "content_type": att.content_type,
        "size_bytes": att.size_bytes,
        "sha256": att.sha256,
        "status": att.status,
        "scan_result": att.scan_result,
        "uploaded_by": str(att.uploaded_by),
        "created_at": att.created_at.isoformat(),
    }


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
    s: Session,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    for_update: bool = False,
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
        raise NotFound("submission not found")
    return sub


def _validate_file_field(schema: dict[str, Any], field_key: str) -> None:
    for sec in schema.get("sections", []):
        for fld in sec.get("fields", []):
            if fld.get("key") == field_key:
                if fld.get("type") != "file":
                    raise ValidationFailed(f"field '{field_key}' is not a file field")
                return
    raise ValidationFailed(f"unknown file field '{field_key}'")


def _safe_delete(ctx: PlatformContext, bucket: str, key: str) -> None:
    try:
        ctx.objects.delete(bucket, key)
    except Exception:  # noqa: BLE001 - cleanup failure must be logged, never mask primary error
        logger.warning("object cleanup failed for bucket=%s key=%s", bucket, key, exc_info=True)


def _scan_and_transition(
    ctx: PlatformContext,
    p: Principal,
    att_id: uuid.UUID,
    key: str,
    data: bytes,
    content_type: str,
    active_scanner: Scanner,
) -> dict[str, Any]:
    """Scan quarantined bytes and transition to `released`, `rejected`, or keep `quarantined`."""
    store = ctx.objects
    verdict: Any = None
    scan_exc: Exception | None = None
    try:
        verdict = active_scanner.scan(data, content_type)
    except Exception as exc:  # noqa: BLE001 - infra failures must keep file quarantined
        scan_exc = exc

    if scan_exc is not None:
        diag = f"scan_unavailable: {type(scan_exc).__name__}"[:200]
        logger.warning(
            "attachment scan failed (keeping quarantined) attachment_id=%s error=%s",
            att_id,
            type(scan_exc).__name__,
        )
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            att = s.get(FormAttachment, att_id)
            if att is None:
                raise NotFound("attachment not found")
            att.status = "quarantined"
            att.scan_result = diag
            audit_event(
                s,
                p,
                "form.attachment.scan_failed",
                "form_attachment",
                att_id,
                {"error_type": type(scan_exc).__name__},
            )
            return _attachment_view(att)

    if not isinstance(verdict, ScanVerdict) or not isinstance(verdict.clean, bool):
        logger.warning(
            "scanner returned invalid verdict (keeping quarantined) attachment_id=%s", att_id
        )
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            att = s.get(FormAttachment, att_id)
            if att is None:
                raise NotFound("attachment not found")
            att.status = "quarantined"
            att.scan_result = "scan_invalid_verdict"
            audit_event(
                s,
                p,
                "form.attachment.scan_failed",
                "form_attachment",
                att_id,
                {"error_type": "invalid_verdict"},
            )
            return _attachment_view(att)

    if not verdict.clean:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            att = s.get(FormAttachment, att_id)
            if att is None:
                _safe_delete(ctx, store.quarantine, key)
                raise NotFound("attachment not found")
            att.status = "rejected"
            att.scan_result = verdict.detail[:200]
            audit_event(
                s,
                p,
                "form.attachment.rejected",
                "form_attachment",
                att_id,
                {"reason": att.scan_result},
            )
            s.add(
                OutboxEvent(
                    tenant_id=p.tenant_id,
                    type="document.invalidated",
                    payload={
                        "source_module": "forms",
                        "source_document_id": str(att_id),
                        "source_sha256": att.sha256,
                        "reason": "rejected",
                    },
                    correlation_id=p.correlation_id,
                )
            )
            view = _attachment_view(att)
        _safe_delete(ctx, store.quarantine, key)
        _safe_delete(ctx, store.released, key)
        return view

    # Confirmed clean: write to released bucket and commit DB transition atomically.
    released_put = False
    try:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            att = s.get(FormAttachment, att_id)
            if att is None:
                raise NotFound("attachment not found")
            store.put(store.released, key, data)
            released_put = True
            att.status = "released"
            att.scan_result = verdict.detail[:200]
            audit_event(s, p, "form.attachment.released", "form_attachment", att_id)
            s.flush()
            view = _attachment_view(att)
    except Exception:
        if released_put:
            _safe_delete(ctx, store.released, key)
        raise

    _safe_delete(ctx, store.quarantine, key)
    return view


def upload_attachment(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    field_key: str,
    filename: str | None,
    data: bytes,
    scanner: Scanner | None = None,
) -> dict[str, Any]:
    """Validate, quarantine, scan, and release/reject (or retain quarantined on outage)."""
    check_perm(ctx, p, "form.submit")
    content_type = validate_upload(data, ctx.settings.max_upload_bytes)
    safe_name = safe_filename(filename)
    sha = hashlib.sha256(data).hexdigest()
    store = ctx.objects
    active_scanner = scanner or (
        scanner_for(ctx.settings) if ctx.settings.env == "production" else SCANNER
    )

    att_id = uuid.uuid4()
    key = tenant_key(p.tenant_id, f"form-{att_id}")

    # 1) Record + quarantine atomically (clean up quarantine object if DB transaction fails).
    quarantined_put = False
    try:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            sub = _scope_submission_write(s, p, submission_id, for_update=True)
            if sub.status not in EDITABLE_SUBMISSION_STATUSES:
                raise InvalidTransition(
                    f"attachments cannot be uploaded when submission is '{sub.status}'"
                )
            scope_form(s, p, sub.form_id)
            ver = get_published_version_for_submission(s, sub.form_id, sub.form_version_id)
            _validate_file_field(ver.schema, field_key)

            # All persisted attachment records (released, quarantined, and rejected)
            # count toward the cap under the parent submission row lock.
            existing_count = s.execute(
                select(func.count(FormAttachment.id)).where(FormAttachment.submission_id == sub.id)
            ).scalar_one()
            if existing_count >= MAX_ATTACHMENTS_PER_SUBMISSION:
                raise ValidationFailed(
                    f"submission cannot exceed {MAX_ATTACHMENTS_PER_SUBMISSION} attachments",
                    errors=[
                        {
                            "field": field_key,
                            "message": (
                                f"cannot exceed {MAX_ATTACHMENTS_PER_SUBMISSION} "
                                "attachments per submission"
                            ),
                        }
                    ],
                )

            att = FormAttachment(
                id=att_id,
                tenant_id=p.tenant_id,
                submission_id=sub.id,
                field_key=field_key,
                storage_key=key,
                filename=safe_name,
                content_type=content_type,
                size_bytes=len(data),
                sha256=sha,
                status="quarantined",
                uploaded_by=p.user_id,
            )
            s.add(att)
            s.flush()
            store.put(store.quarantine, key, data)
            quarantined_put = True
            audit_event(
                s,
                p,
                "form.attachment.uploaded",
                "form_attachment",
                att.id,
                {"submission_id": str(sub.id), "field_key": field_key},
            )
    except Exception:
        if quarantined_put:
            _safe_delete(ctx, store.quarantine, key)
        raise

    # 2) Scan quarantined bytes, then release, reject, or keep quarantined on scanner outage.
    return _scan_and_transition(ctx, p, att_id, key, data, content_type, active_scanner)


def retry_attachment_scan(
    ctx: PlatformContext,
    p: Principal,
    attachment_id: uuid.UUID,
    *,
    scanner: Scanner | None = None,
) -> dict[str, Any]:
    """Controlled retry for a quarantined attachment after a transient scanner outage."""
    if "form.review" not in p.permissions:
        check_perm(ctx, p, "form.submit")
    active_scanner = scanner or (
        scanner_for(ctx.settings) if ctx.settings.env == "production" else SCANNER
    )
    retry_limit_hit = False
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        att = s.execute(
            select(FormAttachment).where(FormAttachment.id == attachment_id).with_for_update()
        ).scalar_one_or_none()
        if att is None:
            raise NotFound("attachment not found")
        if "form.review" in p.permissions and not is_external(p):
            _scope_submission_read(s, p, att.submission_id)
        else:
            _scope_submission_write(s, p, att.submission_id)
        if att.status != "quarantined":
            raise InvalidTransition(
                f"only quarantined attachments can be rescanned (status is '{att.status}')"
            )
        retry_count = s.execute(
            select(func.count(AuditEvent.id)).where(
                AuditEvent.resource_kind == "form_attachment",
                AuditEvent.resource_id == attachment_id,
                AuditEvent.action == "form.attachment.scan_retried",
            )
        ).scalar_one()
        if retry_count >= MAX_ATTACHMENT_SCAN_RETRIES:
            retry_limit_hit = True
            audit_event(
                s,
                p,
                "form.attachment.retry_limit_exceeded",
                "form_attachment",
                attachment_id,
                {"retry_count": retry_count, "max_retries": MAX_ATTACHMENT_SCAN_RETRIES},
            )
        else:
            audit_event(
                s,
                p,
                "form.attachment.scan_retried",
                "form_attachment",
                attachment_id,
                {"attempt": retry_count + 1, "max_retries": MAX_ATTACHMENT_SCAN_RETRIES},
            )
            key = att.storage_key
            content_type = att.content_type
            data = ctx.objects.get(ctx.objects.quarantine, key)

    if retry_limit_hit:
        raise InvalidTransition(
            f"attachment scan retry limit ({MAX_ATTACHMENT_SCAN_RETRIES}) exceeded"
        )

    return _scan_and_transition(ctx, p, attachment_id, key, data, content_type, active_scanner)


def list_stuck_quarantined_attachments(
    ctx: PlatformContext,
    p: Principal,
    *,
    older_than_minutes: int = DEFAULT_QUARANTINE_AGE_MINUTES,
    limit: int = MAX_QUARANTINE_LIST_LIMIT,
) -> list[dict[str, Any]]:
    """Operational listing of attachments stuck in quarantine (internal reviewers only)."""
    if is_external(p):
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="authz.denied",
                resource_kind="form_attachment",
                resource_id=None,
                outcome="denied",
                correlation_id=p.correlation_id,
                metadata={"reason": "external_user_forbidden"},
            )
        raise Forbidden("external users cannot access operational quarantine listings")
    check_perm(ctx, p, "form.review")
    if older_than_minutes < 1:
        raise ValidationFailed("older_than_minutes must be >= 1")
    if limit < 1 or limit > MAX_QUARANTINE_LIST_LIMIT:
        raise ValidationFailed(f"limit must be between 1 and {MAX_QUARANTINE_LIST_LIMIT}")

    cutoff = now_utc() - timedelta(minutes=older_than_minutes)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.execute(
            select(FormAttachment)
            .where(
                FormAttachment.status == "quarantined",
                FormAttachment.created_at <= cutoff,
            )
            .order_by(FormAttachment.created_at.asc(), FormAttachment.id.asc())
            .limit(limit)
        ).scalars()
        items = [_attachment_view(r) for r in rows]
        audit_event(
            s,
            p,
            "form.attachment.quarantine_listed",
            "form_attachment",
            None,
            {"older_than_minutes": older_than_minutes, "limit": limit, "count": len(items)},
        )
        return items


def list_attachments(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    limit: int = DEFAULT_PAGE_LIMIT,
    offset: int = 0,
) -> list[dict[str, Any]]:
    _check_read_perm(ctx, p)
    limit, offset = normalize_pagination(limit, offset)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = _scope_submission_read(s, p, submission_id)
        rows = s.execute(
            select(FormAttachment)
            .where(FormAttachment.submission_id == sub.id)
            .order_by(FormAttachment.created_at.asc(), FormAttachment.id.asc())
            .limit(limit)
            .offset(offset)
        ).scalars()
        return [_attachment_view(r) for r in rows]


def get_attachment(
    ctx: PlatformContext,
    p: Principal,
    attachment_id: uuid.UUID,
) -> dict[str, Any]:
    _check_read_perm(ctx, p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        att = s.get(FormAttachment, attachment_id)
        if att is None:
            raise NotFound("attachment not found")
        _scope_submission_read(s, p, att.submission_id)
        return _attachment_view(att)


def download_attachment(
    ctx: PlatformContext,
    p: Principal,
    attachment_id: uuid.UUID,
) -> tuple[dict[str, Any], bytes]:
    """Retrieve bytes only for a clean, released attachment."""
    _check_read_perm(ctx, p)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        att = s.get(FormAttachment, attachment_id)
        if att is None:
            raise NotFound("attachment not found")
        _scope_submission_read(s, p, att.submission_id)
        if att.status != "released":
            raise Conflict(
                f"attachment in status '{att.status}' cannot be downloaded",
                code="ATTACHMENT_NOT_RELEASED",
            )
        data = ctx.objects.get(ctx.objects.released, att.storage_key)
        audit_event(s, p, "form.attachment.downloaded", "form_attachment", att.id)
        return _attachment_view(att), data
