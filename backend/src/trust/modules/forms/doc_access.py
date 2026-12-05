"""Read-only `DocumentAccessPort` adapter for Form submission attachments (no business logic changes)."""

from __future__ import annotations

import uuid

from sqlalchemy.engine import Engine

from trust.modules.forms.models import FormAttachment, FormSubmission
from trust.shared.ai_ports import ActorSnapshot, ReleasedDocumentRef
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound


class DocumentNotReleased(Conflict):
    code = "DOCUMENT_NOT_RELEASED"
    title = "Document not released"


def authorize_and_get_form_attachment(
    engine: Engine,
    actor: ActorSnapshot,
    source_document_id: uuid.UUID,
    *,
    expected_sha256: str | None = None,
    expected_subject_id: uuid.UUID | None = None,
) -> ReleasedDocumentRef:
    if not any(perm in actor.permissions for perm in ("form.read", "form.review", "form.submit")):
        raise Forbidden("missing permission", required="form.read")
    with tenant_session(actor.tenant_id, engine, actor.user_id) as s:
        att = s.get(FormAttachment, source_document_id)
        if att is None:
            raise NotFound("form attachment not found")
        sub = s.get(FormSubmission, att.submission_id)
        if sub is None:
            raise NotFound("form submission not found")
        if expected_subject_id is not None and att.submission_id != expected_subject_id:
            raise Forbidden("attachment does not belong to the target submission")
        if actor.user_kind == "external":
            if actor.vendor_id is None or sub.vendor_id != actor.vendor_id:
                raise Forbidden("external account cannot access another vendor's form attachment")
        elif (
            "form.read" not in actor.permissions
            and "form.review" not in actor.permissions
            and sub.submitter_id != actor.user_id
        ):
            raise Forbidden("submitter cannot access another user's form attachment")
        if att.status != "released":
            raise DocumentNotReleased(f"form attachment is not released (status='{att.status}')")
        if expected_sha256 is not None and att.sha256 != expected_sha256:
            raise Conflict("form attachment hash mismatch (stale version)")
        return ReleasedDocumentRef(
            source_module="forms",
            source_document_id=att.id,
            sha256=att.sha256,
            classification="internal",
            title=att.filename,
            content_type=att.content_type,
            storage_key=att.storage_key,
            size_bytes=att.size_bytes,
            subject_id=att.submission_id,
        )
