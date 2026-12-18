"""Contracts HTTP API (/api/v1/contracts*, /api/v1/contract-templates*, /api/v1/clause-library*)."""

from __future__ import annotations

import contextlib
import json
import time
import uuid
from datetime import date
from decimal import Decimal
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    File,
    Query,
    Request,
    Response,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
)
from pydantic import BaseModel, EmailStr, Field
from starlette.concurrency import run_in_threadpool

from trust.modules.contracts import enterprise, execution, service, templates
from trust.modules.contracts._common import InvalidTransition
from trust.modules.contracts.collab import (
    CollabConn,
    CollabHub,
    authorize_collab,
    build_collab_hub,
)
from trust.modules.contracts.documents import sanitize_rich_html
from trust.modules.contracts.enterprise_schemas import (
    AiDraftIn,
    AiSimplifyIn,
    AutosaveIn,
    CollaboratorIn,
    CustomFieldsIn,
    DelegateApprovalIn,
    ExtendContractIn,
    ExternalCommentIn,
    ExternalRedlineIn,
    LetterIn,
    NegotiationRoundCloseIn,
    NegotiationRoundCreateIn,
    NotificationPreferencesIn,
    RedlineDecisionIn,
    RedlineIn,
    RetentionPurgeIn,
    ShareAccessIn,
    ShareLinkCreateIn,
    TemplatePreviewIn,
    WitnessAttestIn,
)
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import correlation_id_of, get_ctx, get_principal
from trust.shared.errors import Unauthenticated, ValidationFailed

router = APIRouter(prefix="/api/v1", tags=["contracts"])


# ------------------------------------------------------------------ schemas


class TemplateCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    contract_type: str = Field(min_length=2, max_length=40)
    description: str | None = Field(default=None, max_length=1000)
    body_template: str = Field(min_length=10, max_length=100_000)


class ClauseLibraryCreate(BaseModel):
    key: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=2, max_length=200)
    category: str = Field(min_length=2, max_length=60)
    body: str = Field(min_length=5, max_length=50_000)
    version_no: int = Field(default=1, ge=1)


class PartyIn(BaseModel):
    party_kind: str
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr | None = None
    role_label: str | None = Field(default=None, max_length=80)
    vendor_id: uuid.UUID | None = None


class ContractCreate(BaseModel):
    vendor_id: uuid.UUID
    title: str = Field(min_length=2, max_length=300)
    contract_type: str = Field(min_length=2, max_length=40)
    template_id: uuid.UUID | None = None
    parent_contract_id: uuid.UUID | None = None
    relationship_kind: str = "original"
    value_amount: Decimal | None = Field(default=None, ge=0)
    value_currency: str | None = Field(default=None, min_length=3, max_length=3)
    start_on: date | None = None
    end_on: date | None = None
    renewal_on: date | None = None
    notice_days: int | None = Field(default=None, ge=0, le=3650)
    body_text: str | None = Field(default=None, max_length=200_000)
    summary: str | None = Field(default=None, max_length=2000)
    parties: list[PartyIn] = Field(default_factory=list, max_length=20)
    clause_library_item_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class ContractUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=300)
    value_amount: Decimal | None = Field(default=None, ge=0)
    value_currency: str | None = Field(default=None, min_length=3, max_length=3)
    start_on: date | None = None
    end_on: date | None = None
    renewal_on: date | None = None
    notice_days: int | None = Field(default=None, ge=0, le=3650)


class VersionCreate(BaseModel):
    body_text: str = Field(min_length=1, max_length=200_000)
    summary: str | None = Field(default=None, max_length=2000)
    clause_library_item_ids: list[uuid.UUID] = Field(default_factory=list, max_length=50)


class ClauseAdd(BaseModel):
    clause_type: str = Field(min_length=2, max_length=60)
    title: str = Field(min_length=2, max_length=200)
    body: str = Field(min_length=5, max_length=50_000)
    clause_library_item_id: uuid.UUID | None = None


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    parent_comment_id: uuid.UUID | None = None


class ApprovalStageSpec(BaseModel):
    stage_name: str = Field(min_length=2, max_length=100)
    required_role: str = Field(min_length=2, max_length=80)


class TransitionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)
    stages: list[ApprovalStageSpec] | None = Field(default=None, max_length=5)
    approval_mode: str = Field(default="sequential", max_length=20)


class ApprovalDecisionIn(BaseModel):
    decision: str
    comment: str | None = Field(default=None, max_length=1000)
    stage_no: int | None = Field(default=None, ge=1)


class SignerIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    role: str = Field(default="signer", max_length=80)


class SendSignatureIn(BaseModel):
    signers: list[SignerIn] | None = Field(default=None, max_length=10)
    signing_order: str = Field(default="parallel", max_length=20)


class SandboxEventIn(BaseModel):
    event_type: str
    signer_email: EmailStr | None = None


class ObligationCreate(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    due_on: date
    recurrence: str = "once"
    owner_id: uuid.UUID | None = None


class ObligationUpdate(BaseModel):
    status: str
    evidence_note: str | None = Field(default=None, max_length=1000)


class AiReviewIn(BaseModel):
    decision: str


# ------------------------------------------------------------------ templates & clause library


@router.get("/contract-templates")
def list_templates(
    request: Request,
    status: str | None = Query(None, max_length=20),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": templates.list_templates(get_ctx(request), p, status)}


@router.post("/contract-templates", status_code=201)
def create_template(
    body: TemplateCreate, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return templates.create_template(
        get_ctx(request),
        p,
        name=body.name,
        contract_type=body.contract_type,
        description=body.description,
        body_template=body.body_template,
    )


@router.post("/contract-templates/seed-predefined")
def seed_predefined_templates(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": enterprise.seed_predefined_templates(get_ctx(request), p)}


@router.post("/contract-templates/{template_id}/preview")
def preview_template(
    template_id: uuid.UUID,
    body: TemplatePreviewIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    variables = {k: str(v) for k, v in body.variables.items()}
    return enterprise.render_preview(get_ctx(request), p, template_id, variables)


@router.post("/contract-templates/{template_id}/{action}")
def transition_template(
    template_id: uuid.UUID,
    action: str,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return templates.transition_template(get_ctx(request), p, template_id, action)


@router.get("/clause-library")
def list_clauses(
    request: Request,
    status: str | None = Query(None, max_length=20),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": templates.list_clauses(get_ctx(request), p, status)}


@router.post("/clause-library", status_code=201)
def create_clause(
    body: ClauseLibraryCreate, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return templates.create_clause(
        get_ctx(request),
        p,
        key=body.key,
        title=body.title,
        category=body.category,
        body=body.body,
        version_no=body.version_no,
    )


@router.post("/clause-library/{clause_id}/{action}")
def transition_clause(
    clause_id: uuid.UUID,
    action: str,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return templates.transition_clause(get_ctx(request), p, clause_id, action)


# ------------------------------------------------------------------ contracts (static routes first)


@router.get("/contracts/dashboard")
def dashboard(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return service.dashboard(get_ctx(request), p)


@router.get("/contracts/eligible-vendors")
def eligible_vendors(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return {"items": service.list_eligible_vendors(get_ctx(request), p)}


@router.post("/contracts/signature-webhooks/{provider}")
async def signature_webhook(provider: str, request: Request) -> dict[str, Any]:
    payload_bytes = await request.body()
    sig = request.headers.get("X-Trust-Signature", "")
    ts = request.headers.get("X-Trust-Timestamp", "")
    return execution.process_signature_webhook(
        get_ctx(request),
        provider,
        payload_bytes,
        sig,
        ts,
        correlation_id_of(request),
    )


@router.post("/contracts/ai-suggestions/{suggestion_id}/review")
def review_ai_suggestion(
    suggestion_id: uuid.UUID,
    body: AiReviewIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.review_suggestion(get_ctx(request), p, suggestion_id, body.decision)


# ------------------------------------------------------------------ contracts CRUD & versions


@router.get("/contracts")
def list_contracts(
    request: Request,
    status: str | None = Query(None, max_length=30),
    vendor_id: uuid.UUID | None = Query(None),
    contract_type: str | None = Query(None, max_length=40),
    q: str | None = Query(None, max_length=120),
    expiring_within_days: int | None = Query(None, ge=1, le=3650),
    vendor_status_flag: str | None = Query(None, max_length=20),
    limit: int = Query(service.DEFAULT_PAGE_SIZE, ge=1, le=service.MAX_PAGE_SIZE),
    offset: int = Query(0, ge=0),
    sort: str = Query(
        "created_at", pattern="^(created_at|updated_at|title|status|end_on|value_amount)$"
    ),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    """Paged contract list: ``{items, total, limit, offset}``."""
    return service.list_contracts(
        get_ctx(request),
        p,
        status=status,
        vendor_id=vendor_id,
        contract_type=contract_type,
        q=q,
        expiring_within_days=expiring_within_days,
        vendor_status_flag=vendor_status_flag,
        limit=limit,
        offset=offset,
        sort=sort,
        order=order,
    )


@router.post("/contracts", status_code=201)
def create_contract(
    body: ContractCreate, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    data = service.ContractCreateInput(
        vendor_id=body.vendor_id,
        title=body.title,
        contract_type=body.contract_type,
        template_id=body.template_id,
        parent_contract_id=body.parent_contract_id,
        relationship_kind=body.relationship_kind,
        value_amount=body.value_amount,
        value_currency=body.value_currency,
        start_on=body.start_on,
        end_on=body.end_on,
        renewal_on=body.renewal_on,
        notice_days=body.notice_days,
        body_text=body.body_text,
        summary=body.summary,
        parties=tuple(
            service.PartyInput(
                party_kind=pt.party_kind,
                name=pt.name,
                email=str(pt.email) if pt.email else None,
                role_label=pt.role_label,
                vendor_id=pt.vendor_id,
            )
            for pt in body.parties
        ),
        clause_library_item_ids=tuple(body.clause_library_item_ids),
    )
    return service.create_contract(get_ctx(request), p, data)


@router.get("/contracts/calendar")
def contract_calendar(
    request: Request,
    from_date: date | None = Query(None),
    to_date: date | None = Query(None),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": enterprise.get_calendar_events(
            get_ctx(request), p, from_date=from_date, to_date=to_date
        )
    }


@router.get("/contracts/analytics")
def contract_analytics(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return enterprise.get_analytics(get_ctx(request), p)


@router.get("/contracts/reports/{report_kind}/export")
def export_contract_report(
    report_kind: str,
    request: Request,
    fmt: str = Query("csv"),
    p: Principal = Depends(get_principal),
) -> Response:
    data, name, ctype = enterprise.export_report(
        get_ctx(request), p, report_kind=report_kind, fmt=fmt
    )
    return Response(
        data,
        media_type=ctype,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/contracts/notifications")
def list_contract_notifications(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": enterprise.list_notifications(get_ctx(request), p)}


@router.post("/contracts/notifications/{notification_id}/read")
def mark_contract_notification_read(
    notification_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.mark_notification_read(get_ctx(request), p, notification_id)


@router.get("/contracts/notification-preferences")
def get_contract_notification_preferences(
    request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.get_or_update_preferences(get_ctx(request), p)


@router.put("/contracts/notification-preferences")
def update_contract_notification_preferences(
    body: NotificationPreferencesIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.get_or_update_preferences(
        get_ctx(request),
        p,
        email_enabled=body.email_enabled,
        in_app_enabled=body.in_app_enabled,
        renewal_days_before=body.renewal_days_before,
        obligation_days_before=body.obligation_days_before,
        approval_reminders=body.approval_reminders,
    )


@router.post("/contracts/ai/draft")
def ai_draft_contract(
    body: AiDraftIn, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.ai_draft_contract(
        get_ctx(request),
        p,
        contract_type=body.contract_type,
        title=body.title,
        key_terms=body.key_terms,
    )


@router.post("/contracts/retention/purge")
def purge_contracts_retention(
    body: RetentionPurgeIn | None = None,
    request: Request = None,  # type: ignore[assignment]
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    payload = body or RetentionPurgeIn()
    return enterprise.purge_expired_contracts(
        get_ctx(request),
        p,
        older_than_days=payload.older_than_days,
        dry_run=payload.dry_run,
    )


@router.get("/contracts/{contract_id}")
def get_contract(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return service.get_contract(get_ctx(request), p, contract_id)


@router.put("/contracts/{contract_id}")
def update_contract(
    contract_id: uuid.UUID,
    body: ContractUpdate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.update_contract(
        get_ctx(request), p, contract_id, body.model_dump(exclude_none=True)
    )


@router.post("/contracts/{contract_id}/versions", status_code=201)
def create_version(
    contract_id: uuid.UUID,
    body: VersionCreate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.create_version(
        get_ctx(request),
        p,
        contract_id,
        body_text=body.body_text,
        summary=body.summary,
        clause_library_item_ids=tuple(body.clause_library_item_ids),
    )


@router.get("/contracts/{contract_id}/versions/compare")
def compare_versions(
    contract_id: uuid.UUID,
    request: Request,
    from_version: int = Query(..., ge=1),
    to_version: int = Query(..., ge=1),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.compare_versions(get_ctx(request), p, contract_id, from_version, to_version)


@router.post("/contracts/{contract_id}/versions/{version_no}/documents", status_code=201)
async def upload_version_document(
    contract_id: uuid.UUID,
    version_no: int,
    request: Request,
    file: Annotated[UploadFile, File()],  # noqa: B008
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    limit = ctx.settings.max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise ValidationFailed("file is too large", code="PAYLOAD_TOO_LARGE")
    return service.upload_version_document(ctx, p, contract_id, version_no, file.filename, data)


@router.get("/contracts/{contract_id}/versions/{version_no}/documents/download")
def download_version_document(
    contract_id: uuid.UUID,
    version_no: int,
    request: Request,
    p: Principal = Depends(get_principal),
) -> Response:
    data, name, ctype = service.download_version_document(
        get_ctx(request), p, contract_id, version_no
    )
    return Response(
        data,
        media_type=ctype,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


# ------------------------------------------------------------------ clauses, comments, approvals


@router.post("/contracts/{contract_id}/clauses", status_code=201)
def add_clause(
    contract_id: uuid.UUID,
    body: ClauseAdd,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.add_clause(
        get_ctx(request),
        p,
        contract_id,
        clause_type=body.clause_type,
        title=body.title,
        body=body.body,
        clause_library_item_id=body.clause_library_item_id,
    )


@router.get("/contracts/{contract_id}/comments")
def list_comments(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": service.list_comments(get_ctx(request), p, contract_id)}


@router.post("/contracts/{contract_id}/comments", status_code=201)
def add_comment(
    contract_id: uuid.UUID,
    body: CommentIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.add_comment(
        get_ctx(request), p, contract_id, body.body, parent_comment_id=body.parent_comment_id
    )


@router.post("/contracts/{contract_id}/comments/{comment_id}/resolve")
def resolve_comment(
    contract_id: uuid.UUID,
    comment_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.resolve_comment(get_ctx(request), p, contract_id, comment_id)


@router.post("/contracts/{contract_id}/approve")
def approve_stage(
    contract_id: uuid.UUID,
    body: ApprovalDecisionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.approve_stage(
        get_ctx(request),
        p,
        contract_id,
        decision=body.decision,
        comment=body.comment,
        stage_no=body.stage_no,
    )


@router.post("/contracts/{contract_id}/approvals/{stage_no}/delegate")
def delegate_approval(
    contract_id: uuid.UUID,
    stage_no: int,
    body: DelegateApprovalIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.delegate_approval_stage(
        get_ctx(request),
        p,
        contract_id,
        stage_no,
        to_user_id=body.to_user_id,
        reason=body.reason,
    )


@router.post("/contracts/{contract_id}/send-for-signature")
def send_for_signature(
    contract_id: uuid.UUID,
    body: SendSignatureIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    signers = (
        [{"name": s.name, "email": str(s.email), "role": s.role} for s in body.signers]
        if body.signers
        else None
    )
    return execution.send_for_signature(
        get_ctx(request), p, contract_id, signers, signing_order=body.signing_order
    )


@router.get("/contracts/{contract_id}/signed-document")
def download_signed_document(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> Response:
    data, name, ctype = enterprise.download_signed_document(get_ctx(request), p, contract_id)
    return Response(
        data,
        media_type=ctype,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/contracts/{contract_id}/signature-sandbox-event")
def sandbox_signature_event(
    contract_id: uuid.UUID,
    body: SandboxEventIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return execution.trigger_sandbox_signature_event(
        get_ctx(request),
        p,
        contract_id,
        body.event_type,
        str(body.signer_email) if body.signer_email else None,
    )


@router.get("/contracts/{contract_id}/signature-evidence")
def download_signature_evidence(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> Response:
    data, name = execution.download_signature_evidence(get_ctx(request), p, contract_id)
    return Response(
        data,
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/contracts/{contract_id}/actions/{action}")
def contract_action(
    contract_id: uuid.UUID,
    action: str,
    body: TransitionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    stages = [(st.stage_name, st.required_role) for st in body.stages] if body.stages else None
    return service.transition(
        get_ctx(request),
        p,
        contract_id,
        action,
        reason=body.reason,
        stages=stages,
        approval_mode=body.approval_mode,
    )


# ------------------------------------------------------------------ obligations & AI suggestions


@router.get("/contracts/{contract_id}/obligations")
def list_obligations(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": execution.list_obligations(get_ctx(request), p, contract_id)}


@router.get("/contracts/{contract_id}/obligations/{obligation_id}")
def get_obligation(
    contract_id: uuid.UUID,
    obligation_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return execution.get_obligation(get_ctx(request), p, contract_id, obligation_id)


@router.post("/contracts/{contract_id}/obligations", status_code=201)
def create_obligation(
    contract_id: uuid.UUID,
    body: ObligationCreate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return execution.create_obligation(
        get_ctx(request),
        p,
        contract_id,
        title=body.title,
        description=body.description,
        due_on=body.due_on,
        recurrence=body.recurrence,
        owner_id=body.owner_id,
    )


@router.put("/contracts/{contract_id}/obligations/{obligation_id}")
def update_obligation(
    contract_id: uuid.UUID,
    obligation_id: uuid.UUID,
    body: ObligationUpdate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return execution.update_obligation(
        get_ctx(request),
        p,
        contract_id,
        obligation_id,
        status=body.status,
        evidence_note=body.evidence_note,
    )


@router.post("/contracts/{contract_id}/obligations/{obligation_id}/remind")
def remind_obligation(
    contract_id: uuid.UUID,
    obligation_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return execution.send_obligation_reminder(get_ctx(request), p, contract_id, obligation_id)


@router.get("/contracts/{contract_id}/ai-suggestions")
def list_ai_suggestions(
    contract_id: uuid.UUID,
    request: Request,
    status: str | None = Query(None, max_length=20),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": service.list_suggestions(get_ctx(request), p, contract_id, status)}


# ------------------------------------------------------------------ enterprise extensions


@router.put("/contracts/{contract_id}/autosave")
def autosave_contract(
    contract_id: uuid.UUID,
    body: AutosaveIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.autosave_version(
        get_ctx(request),
        p,
        contract_id,
        body_text=body.body_text,
        rich_html=body.rich_html,
        summary=body.summary,
        expected_content_sha256=body.expected_content_sha256,
    )


@router.post("/contracts/{contract_id}/versions/{version_no}/restore", status_code=201)
def restore_contract_version(
    contract_id: uuid.UUID,
    version_no: int,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.restore_version(get_ctx(request), p, contract_id, version_no)


@router.post("/contracts/{contract_id}/import-docx", status_code=201)
async def import_contract_docx(
    contract_id: uuid.UUID,
    request: Request,
    file: Annotated[UploadFile, File()],
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    data = await file.read(get_ctx(request).settings.max_upload_bytes + 1)
    return enterprise.import_docx_to_version(get_ctx(request), p, contract_id, file.filename, data)


@router.get("/contracts/{contract_id}/export")
def export_contract(
    contract_id: uuid.UUID,
    request: Request,
    fmt: str = Query("pdf"),
    version_no: int | None = Query(None, ge=1),
    p: Principal = Depends(get_principal),
) -> Response:
    data, name, ctype = enterprise.export_contract_document(
        get_ctx(request), p, contract_id, fmt, version_no
    )
    return Response(
        data,
        media_type=ctype,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/contracts/{contract_id}/collaborators")
def list_contract_collaborators(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": enterprise.list_collaborators(get_ctx(request), p, contract_id)}


@router.post("/contracts/{contract_id}/collaborators", status_code=201)
def assign_contract_collaborator(
    contract_id: uuid.UUID,
    body: CollaboratorIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.assign_collaborator(
        get_ctx(request), p, contract_id, user_id=body.user_id, role=body.role
    )


@router.put("/contracts/{contract_id}/custom-fields")
def update_contract_custom_fields(
    contract_id: uuid.UUID,
    body: CustomFieldsIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.update_custom_fields(get_ctx(request), p, contract_id, body.fields())


@router.get("/contracts/{contract_id}/redlines")
def list_contract_redlines(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": enterprise.list_redlines(get_ctx(request), p, contract_id)}


@router.post("/contracts/{contract_id}/redlines", status_code=201)
def create_contract_redline(
    contract_id: uuid.UUID,
    body: RedlineIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_redline(
        get_ctx(request),
        p,
        contract_id,
        section_label=body.section_label,
        original_text=body.original_text,
        proposed_text=body.proposed_text,
        rationale=body.rationale,
    )


@router.post("/contracts/{contract_id}/redlines/{redline_id}/decide")
def decide_contract_redline(
    contract_id: uuid.UUID,
    redline_id: uuid.UUID,
    body: RedlineDecisionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.decide_redline(get_ctx(request), p, contract_id, redline_id, body.decision)


@router.get("/contracts/{contract_id}/activity")
def list_contract_activity(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": enterprise.list_activity_history(get_ctx(request), p, contract_id)}


@router.get("/contracts/{contract_id}/share-links")
def list_contract_share_links(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": enterprise.list_share_links(get_ctx(request), p, contract_id)}


@router.post("/contracts/{contract_id}/share-links", status_code=201)
def create_contract_share_link(
    contract_id: uuid.UUID,
    body: ShareLinkCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_share_link(
        get_ctx(request),
        p,
        contract_id,
        recipient_email=str(body.recipient_email),
        recipient_name=body.recipient_name,
        permission=body.permission,
        expires_in_days=body.expires_in_days,
        password=body.password,
    )


@router.post("/contracts/{contract_id}/share-links/{link_id}/revoke")
def revoke_contract_share_link(
    contract_id: uuid.UUID,
    link_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.revoke_share_link(get_ctx(request), p, contract_id, link_id)


@router.post("/contract-shares/{token}/access")
def access_external_contract_share(
    token: str,
    body: ShareAccessIn | None = None,
    request: Request = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    pw = body.password if body else None
    return enterprise.access_shared_contract(get_ctx(request), token, pw)


@router.post("/contract-shares/{token}/comments", status_code=201)
def external_share_add_comment(
    token: str, body: ExternalCommentIn, request: Request
) -> dict[str, Any]:
    return enterprise.external_share_comment(get_ctx(request), token, body.body, body.password)


@router.post("/contract-shares/{token}/redlines", status_code=201)
def external_share_add_redline(
    token: str, body: ExternalRedlineIn, request: Request
) -> dict[str, Any]:
    return enterprise.external_share_redline(
        get_ctx(request),
        token,
        section_label=body.section_label,
        original_text=body.original_text,
        proposed_text=body.proposed_text,
        rationale=body.rationale,
        password=body.password,
    )


@router.post("/contracts/{contract_id}/extend")
def extend_contract(
    contract_id: uuid.UUID,
    body: ExtendContractIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.extend_contract(
        get_ctx(request),
        p,
        contract_id,
        extension_days=body.extension_days,
        reason=body.reason,
    )


@router.post("/contracts/{contract_id}/letters/{kind}")
def generate_contract_letter(
    contract_id: uuid.UUID,
    kind: str,
    body: LetterIn | None = None,
    fmt: str = Query("pdf", max_length=10),
    request: Request = None,  # type: ignore[assignment]
    p: Principal = Depends(get_principal),
) -> Response:
    reason = body.reason if body else ""
    data, name, ctype = enterprise.generate_lifecycle_letter(
        get_ctx(request), p, contract_id, kind=kind, fmt=fmt, reason=reason
    )
    return Response(
        data,
        media_type=ctype,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/contracts/{contract_id}/obligations/{obligation_id}/evidence", status_code=201)
async def upload_obligation_evidence(
    contract_id: uuid.UUID,
    obligation_id: uuid.UUID,
    request: Request,
    file: Annotated[UploadFile, File()],
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    data = await file.read(get_ctx(request).settings.max_upload_bytes + 1)
    return enterprise.upload_obligation_evidence(
        get_ctx(request), p, contract_id, obligation_id, file.filename, data
    )


@router.get("/contracts/{contract_id}/ai/recommend-clauses")
def ai_recommend_contract_clauses(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.ai_recommend_clauses(get_ctx(request), p, contract_id)


@router.post("/contracts/{contract_id}/ai/simplify")
def ai_simplify_contract(
    contract_id: uuid.UUID,
    body: AiSimplifyIn | None = None,
    request: Request = None,  # type: ignore[assignment]
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    text = body.text if body else None
    return enterprise.ai_simplify_language(get_ctx(request), p, contract_id, text)


@router.post("/contracts/{contract_id}/witness-attest")
def attest_contract_witness(
    contract_id: uuid.UUID,
    body: WitnessAttestIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.attest_witness(
        get_ctx(request),
        p,
        contract_id,
        witness_name=body.witness_name,
        witness_email=str(body.witness_email),
        statement=body.statement,
    )


# --------------------------------------------------------------- Negotiation rounds


@router.get("/contracts/{contract_id}/negotiation-rounds")
def list_negotiation_rounds(
    contract_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": enterprise.list_negotiation_rounds(get_ctx(request), p, contract_id)}


@router.post("/contracts/{contract_id}/negotiation-rounds", status_code=201)
def create_negotiation_round(
    contract_id: uuid.UUID,
    body: NegotiationRoundCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_negotiation_round(get_ctx(request), p, contract_id, title=body.title)


@router.post("/contracts/{contract_id}/negotiation-rounds/{round_no}/close")
def close_negotiation_round(
    contract_id: uuid.UUID,
    round_no: int,
    request: Request,
    body: NegotiationRoundCloseIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.close_negotiation_round(
        get_ctx(request),
        p,
        contract_id,
        round_no,
        summary=body.summary if body else None,
    )


_COLLAB_MAX_FRAME_CHARS = 600_000
_COLLAB_MAX_MALFORMED = 5
# A successful edit authorization is reused for this long, so keystroke-rate draft_sync frames do
# not each cost several DB round-trips. A revoked role/status therefore takes effect within it.
_COLLAB_AUTHZ_TTL_SECONDS = 5.0


def _collab_hub(websocket: WebSocket) -> CollabHub:
    """One hub per process, created lazily and closed from the application lifespan."""
    hub: CollabHub | None = getattr(websocket.app.state, "collab_hub", None)
    if hub is None:
        hub = build_collab_hub(websocket.app.state.ctx.settings.redis_url)
        websocket.app.state.collab_hub = hub
    return hub


@router.websocket("/contracts/{contract_id}/collab")
async def contract_collab_ws(
    websocket: WebSocket,
    contract_id: uuid.UUID,
    token: str = Query(...),
) -> None:
    """Live co-authoring: presence for readers, ``draft_sync`` only for editors.

    Close codes: 4403 forbidden (no access, external user, or a viewer sending ``draft_sync``),
    4401 session ended, 1003 repeated malformed frames, 1009 oversized frame.
    """
    ctx = websocket.app.state.ctx
    try:
        p = await run_in_threadpool(authorize_collab, ctx, token, contract_id, require_edit=False)
    except Exception:  # noqa: BLE001 - reject unauthorized or cross-tenant WS connections
        await websocket.close(code=4403)
        return

    await websocket.accept()
    hub = _collab_hub(websocket)
    room = f"{p.tenant_id}:{contract_id}"
    conn = CollabConn(websocket, str(p.user_id))
    await hub.join(room, conn)
    malformed = 0
    edit_authorized_until = 0.0

    async def reject(code: str) -> None:
        with contextlib.suppress(Exception):
            await websocket.send_json({"type": "error", "code": code})

    try:
        while True:
            raw = await websocket.receive_text()
            if len(raw) > _COLLAB_MAX_FRAME_CHARS:
                await websocket.close(code=1009)
                return
            try:
                msg = json.loads(raw)
            except ValueError:
                msg = None
            body_text = msg.get("body_text", "") if isinstance(msg, dict) else None
            rich_html = msg.get("rich_html", "") if isinstance(msg, dict) else None
            if (
                not isinstance(msg, dict)
                or msg.get("type") != "draft_sync"
                or not isinstance(body_text, str)
                or not isinstance(rich_html, str)
            ):
                malformed += 1
                await reject("invalid_message")
                if malformed >= _COLLAB_MAX_MALFORMED:
                    await websocket.close(code=1003)
                    return
                continue
            malformed = 0
            if time.monotonic() >= edit_authorized_until:
                try:
                    # Permissions and status are read fresh from the DB (not from the token).
                    await run_in_threadpool(
                        authorize_collab, ctx, token, contract_id, require_edit=True
                    )
                except InvalidTransition:
                    await reject("contract_not_editable")
                    continue
                except Unauthenticated:
                    await websocket.close(code=4401)
                    return
                except Exception:  # noqa: BLE001 - Forbidden, NotFound, anything else: deny
                    await websocket.close(code=4403)
                    return
                edit_authorized_until = time.monotonic() + _COLLAB_AUTHZ_TTL_SECONDS
            await hub.publish(
                room,
                {
                    "type": "draft_sync",
                    "user_id": conn.user_id,
                    "body_text": body_text[:200_000],
                    "rich_html": sanitize_rich_html(rich_html),
                },
                origin=conn,
            )
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        await hub.leave(room, conn)
