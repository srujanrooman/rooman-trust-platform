"""Step 19: Privacy & Compliance HTTP API (/api/v1/privacy/*)."""

from __future__ import annotations

import json
import uuid
from datetime import date, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.datastructures import UploadFile

from trust.modules.privacy_compliance import (
    assessments,
    controls,
    dsar,
    evidence,
    holds,
    inventory,
    retention,
)
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal
from trust.shared.errors import ValidationFailed
from trust.shared.files import PayloadTooLarge

router = APIRouter(prefix="/api/v1/privacy", tags=["privacy"])


# ------------------------------------------------------------------ schemas


class ProcessingRecordCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_key: str = Field(min_length=1, max_length=80)
    name: str = Field(min_length=1, max_length=200)
    purpose: str = Field(min_length=1)
    lawful_basis: str = Field(min_length=1, max_length=40)
    data_categories: list[str]
    data_subjects: list[str]
    data_classification: str = Field(min_length=1, max_length=20)
    owner_department: str = Field(min_length=1, max_length=120)
    status: str = Field(default="draft", max_length=20)
    lawful_basis_notes: str | None = None
    consent_mechanism: str | None = Field(default=None, max_length=200)
    cloud_ai_eligible: bool = False
    cross_border_transfer: bool = False
    transfer_safeguards: str | None = None
    retention_rule_id: uuid.UUID | None = None


class ProcessingRecordUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, max_length=200)
    purpose: str | None = None
    lawful_basis: str | None = Field(default=None, max_length=40)
    lawful_basis_notes: str | None = None
    consent_mechanism: str | None = Field(default=None, max_length=200)
    data_categories: list[str] | None = None
    data_subjects: list[str] | None = None
    data_classification: str | None = Field(default=None, max_length=20)
    owner_department: str | None = Field(default=None, max_length=120)
    cloud_ai_eligible: bool | None = None
    cross_border_transfer: bool | None = None
    transfer_safeguards: str | None = None
    retention_rule_id: uuid.UUID | None = None
    status: str | None = Field(default=None, max_length=20)


class RetentionRuleCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rule_key: str = Field(min_length=1, max_length=80)
    module_scope: str = Field(min_length=1, max_length=40)
    data_class: str = Field(min_length=1, max_length=40)
    anchor_event: str = Field(min_length=1, max_length=60)
    retention_days: int = Field(ge=1)
    action: str = Field(min_length=1, max_length=20)
    priority: int = Field(default=100, ge=0)


class RetentionRuleActivateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LegalHoldCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hold_code: str = Field(min_length=1, max_length=80)
    scope_module: str = Field(min_length=1, max_length=40)
    reason_code: str = Field(min_length=1, max_length=60)
    reason: str = Field(min_length=1)
    scope_subject_id: uuid.UUID | None = None
    scope_subject_ref: str | None = Field(default=None, max_length=200)
    notes: str | None = None


class LegalHoldReleaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    release_reason: str = Field(min_length=1)
    notes: str | None = None


class DeletionAssessmentCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope_module: str = Field(min_length=1, max_length=40)
    subject_ref: str = Field(min_length=1, max_length=200)
    subject_id: uuid.UUID | None = None
    privacy_request_id: uuid.UUID | None = None
    retention_rule_id: uuid.UUID | None = None
    data_class: str | None = Field(default=None, max_length=40)
    idempotency_key: str | None = Field(default=None, max_length=120)
    as_of: datetime | None = None
    dry_run: bool = True


class ControlCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    control_code: str = Field(min_length=1, max_length=80)
    framework: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1)
    owner_user_id: uuid.UUID | None = None
    status: str = Field(default="not_started", max_length=30)


class ControlUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    framework: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, max_length=200)
    description: str | None = None
    owner_user_id: uuid.UUID | None = None
    status: str | None = Field(default=None, max_length=30)


class EvidenceRegisterJsonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=200)
    evidence_type: str = Field(min_length=1, max_length=30)
    external_ref: str | None = Field(default=None, max_length=500)
    valid_until: date | None = None


class EvidenceVerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_notes: str | None = None


class DsarCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_number: str = Field(min_length=1, max_length=80)
    kind: str = Field(min_length=1, max_length=30)
    subject_ref: str = Field(min_length=1, max_length=200)
    subject_email: str | None = Field(default=None, max_length=320)
    requester_name: str | None = Field(default=None, max_length=200)
    due_at: datetime | None = None


class DsarVerifyIdentityIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    verification_method: str = Field(min_length=1, max_length=60)
    verification_notes: str | None = None


class DsarRejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str = Field(min_length=1, max_length=60)
    outcome_reason: str = Field(min_length=1)


class DsarCompleteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: str = Field(min_length=1, max_length=30)
    fulfilment_evidence_ref: str = Field(min_length=1, max_length=500)
    fulfilment_scope_json: dict[str, Any]
    outcome_reason: str | None = None
    reason_code: str | None = Field(default=None, max_length=60)


# ------------------------------------------------------------------ helpers


async def _parse_evidence_submission(request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith("multipart/form-data"):
        form = await request.form()
        title_raw = form.get("title")
        if not isinstance(title_raw, str):
            raise ValidationFailed("title is required")
        ev_type_raw = form.get("evidence_type")
        evidence_type = ev_type_raw if isinstance(ev_type_raw, str) else "uploaded_file"
        ext_ref_raw = form.get("external_ref")
        external_ref = ext_ref_raw if isinstance(ext_ref_raw, str) else None
        valid_until_raw = form.get("valid_until")
        valid_until: date | None = None
        if isinstance(valid_until_raw, str) and valid_until_raw.strip():
            try:
                valid_until = date.fromisoformat(valid_until_raw.strip())
            except ValueError as exc:
                raise ValidationFailed("valid_until must be ISO YYYY-MM-DD") from exc
        file_obj = form.get("file")
        file_name: str | None = None
        data: bytes | None = None
        if isinstance(file_obj, UploadFile):
            file_name = file_obj.filename
            limit = ctx.settings.max_upload_bytes
            data = await file_obj.read(limit + 1)
            if len(data) > limit:
                raise PayloadTooLarge(f"file exceeds {limit} bytes")
        return {
            "title": title_raw,
            "evidence_type": evidence_type,
            "file_name": file_name,
            "data": data,
            "external_ref": external_ref,
            "valid_until": valid_until,
        }

    try:
        raw_body = await request.json()
    except json.JSONDecodeError as exc:
        raise ValidationFailed("Invalid JSON request body") from exc
    try:
        body = EvidenceRegisterJsonIn.model_validate(raw_body)
    except ValidationError as exc:
        fields = ", ".join(
            ".".join(str(part) for part in err.get("loc", ())) or "body" for err in exc.errors()
        )
        raise ValidationFailed(f"Invalid evidence payload: {fields}") from exc
    return {
        "title": body.title,
        "evidence_type": body.evidence_type,
        "file_name": None,
        "data": None,
        "external_ref": body.external_ref,
        "valid_until": body.valid_until,
    }


# ------------------------------------------------------------------ processing records


@router.get("/processing-records")
def list_processing_records(
    request: Request,
    status: str | None = Query(default=None, max_length=20),
    data_classification: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": inventory.list_processing_records(
            get_ctx(request),
            p,
            status=status,
            data_classification=data_classification,
            limit=limit,
            offset=offset,
        )
    }


@router.post("/processing-records", status_code=201)
def create_processing_record(
    body: ProcessingRecordCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return inventory.create_processing_record(
        get_ctx(request),
        p,
        record_key=body.record_key,
        name=body.name,
        purpose=body.purpose,
        lawful_basis=body.lawful_basis,
        data_categories=body.data_categories,
        data_subjects=body.data_subjects,
        data_classification=body.data_classification,
        owner_department=body.owner_department,
        status=body.status,
        lawful_basis_notes=body.lawful_basis_notes,
        consent_mechanism=body.consent_mechanism,
        cloud_ai_eligible=body.cloud_ai_eligible,
        cross_border_transfer=body.cross_border_transfer,
        transfer_safeguards=body.transfer_safeguards,
        retention_rule_id=body.retention_rule_id,
    )


@router.get("/processing-records/{record_id}")
def get_processing_record(
    record_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return inventory.get_processing_record(get_ctx(request), p, record_id=record_id)


@router.patch("/processing-records/{record_id}")
def update_processing_record(
    record_id: uuid.UUID,
    body: ProcessingRecordUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    updates = {field: getattr(body, field) for field in body.model_fields_set}
    return inventory.update_processing_record(get_ctx(request), p, record_id=record_id, **updates)


# ------------------------------------------------------------------ retention rules


@router.get("/retention-rules")
def list_retention_rules(
    request: Request,
    status: str | None = Query(default=None, max_length=20),
    module_scope: str | None = Query(default=None, max_length=40),
    data_class: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": retention.list_retention_rules(
            get_ctx(request),
            p,
            status=status,
            module_scope=module_scope,
            data_class=data_class,
            limit=limit,
            offset=offset,
        )
    }


@router.post("/retention-rules", status_code=201)
def create_retention_rule(
    body: RetentionRuleCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return retention.create_retention_rule(
        get_ctx(request),
        p,
        rule_key=body.rule_key,
        module_scope=body.module_scope,
        data_class=body.data_class,
        anchor_event=body.anchor_event,
        retention_days=body.retention_days,
        action=body.action,
        priority=body.priority,
    )


@router.get("/retention-rules/{rule_id}")
def get_retention_rule(
    rule_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return retention.get_retention_rule(get_ctx(request), p, rule_id=rule_id)


@router.post("/retention-rules/{rule_id}/activate")
def activate_retention_rule(
    rule_id: uuid.UUID,
    request: Request,
    _body: RetentionRuleActivateIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return retention.activate_retention_rule(get_ctx(request), p, rule_id=rule_id)


@router.post("/retention-rules/{rule_id}/retire")
def retire_retention_rule(
    rule_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return retention.retire_retention_rule(get_ctx(request), p, rule_id=rule_id)


# ------------------------------------------------------------------ legal holds


@router.get("/legal-holds")
def list_legal_holds(
    request: Request,
    status: str | None = Query(default=None, max_length=20),
    scope_module: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": holds.list_legal_holds(
            get_ctx(request),
            p,
            status=status,
            scope_module=scope_module,
            limit=limit,
            offset=offset,
        )
    }


@router.post("/legal-holds", status_code=201)
def place_legal_hold(
    body: LegalHoldCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return holds.place_legal_hold(
        get_ctx(request),
        p,
        hold_code=body.hold_code,
        scope_module=body.scope_module,
        reason_code=body.reason_code,
        reason=body.reason,
        scope_subject_id=body.scope_subject_id,
        scope_subject_ref=body.scope_subject_ref,
        notes=body.notes,
    )


@router.get("/legal-holds/{hold_id}")
def get_legal_hold(
    hold_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return holds.get_legal_hold(get_ctx(request), p, hold_id=hold_id)


@router.post("/legal-holds/{hold_id}/release")
def release_legal_hold(
    hold_id: uuid.UUID,
    body: LegalHoldReleaseIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return holds.release_legal_hold(
        get_ctx(request),
        p,
        hold_id=hold_id,
        release_reason=body.release_reason,
        notes=body.notes,
    )


# ------------------------------------------------------------------ deletion assessments


@router.get("/deletion-assessments")
def list_deletion_assessments(
    request: Request,
    status: str | None = Query(default=None, max_length=40),
    scope_module: str | None = Query(default=None, max_length=40),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": assessments.list_deletion_assessments(
            get_ctx(request),
            p,
            status=status,
            scope_module=scope_module,
            limit=limit,
            offset=offset,
        )
    }


@router.post("/deletion-assessments", status_code=201)
def create_deletion_assessment(
    body: DeletionAssessmentCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    if body.dry_run is not True:
        raise ValidationFailed("Only dry_run=true assessments are permitted in Step 19")
    return assessments.create_deletion_assessment(
        get_ctx(request),
        p,
        scope_module=body.scope_module,
        subject_ref=body.subject_ref,
        subject_id=body.subject_id,
        privacy_request_id=body.privacy_request_id,
        retention_rule_id=body.retention_rule_id,
        data_class=body.data_class,
        idempotency_key=body.idempotency_key,
        as_of=body.as_of,
    )


@router.get("/deletion-assessments/{assessment_id}")
def get_deletion_assessment(
    assessment_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return assessments.get_deletion_assessment(get_ctx(request), p, assessment_id=assessment_id)


# ------------------------------------------------------------------ controls & evidence


@router.get("/controls")
def list_controls(
    request: Request,
    framework: str | None = Query(default=None, max_length=80),
    status: str | None = Query(default=None, max_length=30),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": controls.list_controls(
            get_ctx(request),
            p,
            framework=framework,
            status=status,
            limit=limit,
            offset=offset,
        )
    }


@router.post("/controls", status_code=201)
def create_control(
    body: ControlCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return controls.create_control(
        get_ctx(request),
        p,
        control_code=body.control_code,
        framework=body.framework,
        title=body.title,
        description=body.description,
        owner_user_id=body.owner_user_id,
        status=body.status,
    )


@router.get("/controls/{control_id}")
def get_control(
    control_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return controls.get_control(get_ctx(request), p, control_id=control_id)


@router.patch("/controls/{control_id}")
def update_control(
    control_id: uuid.UUID,
    body: ControlUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    updates = {field: getattr(body, field) for field in body.model_fields_set}
    return controls.update_control(get_ctx(request), p, control_id=control_id, **updates)


@router.get("/controls/{control_id}/evidence")
def list_control_evidence(
    control_id: uuid.UUID,
    request: Request,
    status: str | None = Query(default=None, max_length=30),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": evidence.list_evidence(
            get_ctx(request),
            p,
            control_id=control_id,
            status=status,
            limit=limit,
            offset=offset,
        )
    }


@router.post("/controls/{control_id}/evidence", status_code=201)
async def register_control_evidence(
    control_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    payload = await _parse_evidence_submission(request)
    return evidence.register_evidence(
        get_ctx(request),
        p,
        control_id=control_id,
        **payload,
    )


@router.get("/evidence/{evidence_id}")
def get_evidence_item(
    evidence_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return evidence.get_evidence(get_ctx(request), p, evidence_id=evidence_id)


@router.post("/evidence/{evidence_id}/verify")
def verify_evidence_item(
    evidence_id: uuid.UUID,
    request: Request,
    body: EvidenceVerifyIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return evidence.verify_evidence(
        get_ctx(request),
        p,
        evidence_id=evidence_id,
        verification_notes=body.verification_notes if body else None,
    )


# ------------------------------------------------------------------ DSARs


@router.get("/requests")
def list_privacy_requests(
    request: Request,
    status: str | None = Query(default=None, max_length=30),
    kind: str | None = Query(default=None, max_length=30),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": dsar.list_privacy_requests(
            get_ctx(request),
            p,
            status=status,
            kind=kind,
            limit=limit,
            offset=offset,
        )
    }


@router.post("/requests", status_code=201)
def create_privacy_request(
    body: DsarCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dsar.create_privacy_request(
        get_ctx(request),
        p,
        request_number=body.request_number,
        kind=body.kind,
        subject_ref=body.subject_ref,
        subject_email=body.subject_email,
        requester_name=body.requester_name,
        due_at=body.due_at,
    )


@router.get("/requests/{request_id}")
def get_privacy_request(
    request_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dsar.get_privacy_request(get_ctx(request), p, request_id=request_id)


@router.get("/requests/{request_id}/evidence")
def list_request_evidence(
    request_id: uuid.UUID,
    request: Request,
    status: str | None = Query(default=None, max_length=30),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": evidence.list_evidence(
            get_ctx(request),
            p,
            privacy_request_id=request_id,
            status=status,
            limit=limit,
            offset=offset,
        )
    }


@router.post("/requests/{request_id}/evidence", status_code=201)
async def register_request_evidence(
    request_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    payload = await _parse_evidence_submission(request)
    return evidence.register_evidence(
        get_ctx(request),
        p,
        privacy_request_id=request_id,
        **payload,
    )


@router.post("/requests/{request_id}/verify-identity")
def verify_request_identity(
    request_id: uuid.UUID,
    body: DsarVerifyIdentityIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dsar.verify_request_identity(
        get_ctx(request),
        p,
        request_id=request_id,
        verification_method=body.verification_method,
        verification_notes=body.verification_notes,
    )


@router.post("/requests/{request_id}/start")
def start_privacy_request(
    request_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dsar.start_privacy_request(get_ctx(request), p, request_id=request_id)


@router.post("/requests/{request_id}/reject")
def reject_privacy_request(
    request_id: uuid.UUID,
    body: DsarRejectIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dsar.reject_privacy_request(
        get_ctx(request),
        p,
        request_id=request_id,
        reason_code=body.reason_code,
        outcome_reason=body.outcome_reason,
    )


@router.post("/requests/{request_id}/complete")
def complete_privacy_request(
    request_id: uuid.UUID,
    body: DsarCompleteIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dsar.complete_privacy_request(
        get_ctx(request),
        p,
        request_id=request_id,
        outcome=body.outcome,
        fulfilment_evidence_ref=body.fulfilment_evidence_ref,
        fulfilment_scope_json=body.fulfilment_scope_json,
        outcome_reason=body.outcome_reason,
        reason_code=body.reason_code,
    )


@router.post("/requests/{request_id}/close")
def close_privacy_request(
    request_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return dsar.close_privacy_request(get_ctx(request), p, request_id=request_id)
