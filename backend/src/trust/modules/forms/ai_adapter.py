"""Forms subject authorization, input minimization, and advisory-only ApplyPort adapter."""

from __future__ import annotations

import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from trust.modules.forms.models import Form, FormAttachment, FormSubmission, FormVersion
from trust.modules.forms.submissions import EDITABLE_SUBMISSION_STATUSES
from trust.shared.ai_ports import ActorSnapshot
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

FORMS_REVIEWER_TASKS = frozenset(
    {"form_response_analysis", "form_submission_summary", "form_evidence_consistency"}
)
FORMS_SUBMITTER_TASKS = frozenset({"form_validation_assistance"})

_PII_FIELD_TYPES = frozenset({"email"})
_PII_KEY_TOKENS = (
    "email",
    "phone",
    "mobile",
    "ssn",
    "tax_id",
    "pan",
    "aadhaar",
    "passport",
    "bank_account",
    "ifsc",
    "password",
    "secret",
    "token",
)


def compute_submission_state_hash(
    form_version_id: uuid.UUID,
    status: str,
    answers: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {
            "form_version_id": str(form_version_id),
            "status": status,
            "answers": answers,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _is_pii_field(field_key: str, field_type: str | None) -> bool:
    if field_type in _PII_FIELD_TYPES:
        return True
    lower = field_key.lower()
    return any(tok in lower for tok in _PII_KEY_TOKENS)


def _extract_schema_fields(schema: dict[str, Any]) -> list[dict[str, Any]]:
    fields: list[dict[str, Any]] = []
    for sec in schema.get("sections", []):
        for fld in sec.get("fields", []):
            key = fld.get("key")
            if not isinstance(key, str):
                continue
            fields.append(
                {
                    "key": key,
                    "label": str(fld.get("label") or key),
                    "type": str(fld.get("type") or "text"),
                    "required": bool(fld.get("required", False)),
                    "has_condition": fld.get("condition") is not None,
                }
            )
    return fields


def _minimize_answers(
    schema_fields: list[dict[str, Any]],
    answers: dict[str, Any],
) -> dict[str, Any]:
    type_by_key = {f["key"]: f["type"] for f in schema_fields}
    out: dict[str, Any] = {}
    for k, v in answers.items():
        if _is_pii_field(str(k), type_by_key.get(str(k))):
            out[str(k)] = {"provided": v not in (None, "", []), "redacted": True}
        else:
            out[str(k)] = v
    return out


def authorize_and_summarize_submission(
    engine: Engine,
    actor: ActorSnapshot,
    submission_id: uuid.UUID,
    *,
    task_key: str | None = None,
) -> dict[str, Any]:
    """Authorize caller for `submission_id` and return minimized task-specific context."""
    effective_task = task_key or "form_response_analysis"
    if effective_task not in (FORMS_REVIEWER_TASKS | FORMS_SUBMITTER_TASKS):
        raise ValidationFailed(f"unsupported Forms AI task '{effective_task}'")

    if effective_task in FORMS_SUBMITTER_TASKS:
        if "form.submit" not in actor.permissions:
            raise Forbidden("missing permission", required="form.submit")
    else:
        if actor.user_kind == "external":
            raise Forbidden("external accounts cannot access reviewer-facing Forms AI tasks")
        if "form.read" not in actor.permissions and "form.review" not in actor.permissions:
            raise Forbidden("missing permission", required="form.read")

    with tenant_session(actor.tenant_id, engine, actor.user_id) as s:
        sub = s.get(FormSubmission, submission_id)
        if sub is None:
            raise NotFound("form submission not found")

        if actor.user_kind == "external" and (
            actor.vendor_id is None or sub.vendor_id != actor.vendor_id
        ):
            raise Forbidden("external account cannot access another vendor's form submission")

        if effective_task in FORMS_SUBMITTER_TASKS:
            if sub.submitter_id != actor.user_id:
                raise Forbidden(
                    "submitter validation assistance is restricted to your own submission"
                )
            if sub.status not in EDITABLE_SUBMISSION_STATUSES:
                raise Conflict(
                    f"validation assistance is only available for draft or returned submissions "
                    f"(status='{sub.status}')"
                )
        else:
            if sub.status != "submitted":
                raise Conflict(
                    f"reviewer analysis is only available for submitted submissions "
                    f"(status='{sub.status}')"
                )

        form = s.get(Form, sub.form_id)
        ver = s.get(FormVersion, sub.form_version_id)
        if form is None or ver is None:
            raise NotFound("parent form or version not found")

        released_atts = (
            s.execute(
                select(FormAttachment)
                .where(
                    FormAttachment.submission_id == sub.id,
                    FormAttachment.status == "released",
                )
                .order_by(FormAttachment.created_at)
            )
            .scalars()
            .all()
        )

        schema_fields = _extract_schema_fields(ver.schema or {})
        answers = dict(sub.answers or {})
        state_hash = compute_submission_state_hash(sub.form_version_id, sub.status, answers)
        minimized_answers = _minimize_answers(schema_fields, answers)
        att_meta = [
            {
                "attachment_id": str(a.id),
                "field_key": a.field_key,
                "filename": a.filename,
                "sha256": a.sha256,
            }
            for a in released_atts
        ]

        base_ctx: dict[str, Any] = {
            "submission_id": str(sub.id),
            "form_id": str(form.id),
            "form_key": form.key,
            "form_title": form.title,
            "form_version_id": str(ver.id),
            "form_version_no": ver.version_no,
            "submission_status": sub.status,
            "subject_state_hash": state_hash,
        }

        if effective_task == "form_validation_assistance":
            attached_fields = {a.field_key for a in released_atts}
            missing_required = [
                f["key"]
                for f in schema_fields
                if f["required"]
                and (
                    (f["type"] == "file" and f["key"] not in attached_fields)
                    or (f["type"] != "file" and answers.get(f["key"]) in (None, "", []))
                )
            ]
            return {
                **base_ctx,
                "schema_fields": schema_fields,
                "missing_required_fields": missing_required,
                "answers": minimized_answers,
                "released_attachments": [
                    {
                        "attachment_id": a["attachment_id"],
                        "field_key": a["field_key"],
                        "filename": a["filename"],
                    }
                    for a in att_meta
                ],
            }

        if effective_task == "form_submission_summary":
            return {
                **base_ctx,
                "answers": minimized_answers,
                "released_attachment_count": len(att_meta),
                "released_attachments": [
                    {
                        "attachment_id": a["attachment_id"],
                        "field_key": a["field_key"],
                        "filename": a["filename"],
                    }
                    for a in att_meta
                ],
            }

        if effective_task == "form_evidence_consistency":
            return {
                **base_ctx,
                "file_fields": [f["key"] for f in schema_fields if f["type"] == "file"],
                "answers": minimized_answers,
                "released_attachments": att_meta,
            }

        # form_response_analysis
        return {
            **base_ctx,
            "schema_fields": schema_fields,
            "answers": minimized_answers,
            "released_attachments": att_meta,
        }


def apply_form_ai_result(
    session: Any,
    actor: ActorSnapshot,
    *,
    task_key: str,
    subject_kind: str,
    subject_id: uuid.UUID,
    source_document_ids: tuple[uuid.UUID, ...],
    payload: dict[str, Any],
) -> bool:
    """Forms AI is strictly advisory-only and must never modify Forms records."""
    raise Forbidden(
        "Forms AI tasks are advisory-only and cannot modify submission records or lifecycle state"
    )
