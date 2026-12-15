"""Contracts HTTP API (/api/v1/contracts*, /api/v1/contract-templates*, /api/v1/clause-library*)."""

from __future__ import annotations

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

from trust.modules.contracts import enterprise, execution, service, templates
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import correlation_id_of, get_ctx, get_principal
from trust.shared.errors import ValidationFailed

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
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    raw_vars = body.get("variables") or {}
    variables = {str(k): str(v) for k, v in raw_vars.items()} if isinstance(raw_vars, dict) else {}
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
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": service.list_contracts(
            get_ctx(request),
            p,
            status=status,
            vendor_id=vendor_id,
            contract_type=contract_type,
            q=q,
            expiring_within_days=expiring_within_days,
            vendor_status_flag=vendor_status_flag,
        )
    }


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
    body: dict[str, Any], request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.get_or_update_preferences(
        get_ctx(request),
        p,
        email_enabled=body.get("email_enabled"),
        in_app_enabled=body.get("in_app_enabled"),
        renewal_days_before=body.get("renewal_days_before"),
        obligation_days_before=body.get("obligation_days_before"),
        approval_reminders=body.get("approval_reminders"),
    )


@router.post("/contracts/ai/draft")
def ai_draft_contract(
    body: dict[str, Any], request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.ai_draft_contract(
        get_ctx(request),
        p,
        contract_type=str(body.get("contract_type", "msa")),
        title=str(body.get("title", "")),
        key_terms=str(body.get("key_terms", "")),
    )


@router.post("/contracts/retention/purge")
def purge_contracts_retention(
    body: dict[str, Any] | None = None,
    request: Request = None,  # type: ignore[assignment]
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    payload = body or {}
    return enterprise.purge_expired_contracts(
        get_ctx(request),
        p,
        older_than_days=int(payload.get("older_than_days", 365)),
        dry_run=bool(payload.get("dry_run", True)),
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
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.delegate_approval_stage(
        get_ctx(request),
        p,
        contract_id,
        stage_no,
        to_user_id=uuid.UUID(str(body["to_user_id"])),
        reason=body.get("reason"),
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
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.autosave_version(
        get_ctx(request),
        p,
        contract_id,
        body_text=str(body.get("body_text", "")),
        rich_html=body.get("rich_html"),
        summary=body.get("summary"),
        expected_content_sha256=body.get("expected_content_sha256"),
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
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.assign_collaborator(
        get_ctx(request),
        p,
        contract_id,
        user_id=uuid.UUID(str(body["user_id"])),
        role=str(body.get("role", "reviewer")),
    )


@router.put("/contracts/{contract_id}/custom-fields")
def update_contract_custom_fields(
    contract_id: uuid.UUID,
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    raw_fields = body.get("custom_fields")
    fields = dict(raw_fields) if isinstance(raw_fields, dict) else dict(body)
    return enterprise.update_custom_fields(get_ctx(request), p, contract_id, fields)


@router.get("/contracts/{contract_id}/redlines")
def list_contract_redlines(
    contract_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": enterprise.list_redlines(get_ctx(request), p, contract_id)}


@router.post("/contracts/{contract_id}/redlines", status_code=201)
def create_contract_redline(
    contract_id: uuid.UUID,
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_redline(
        get_ctx(request),
        p,
        contract_id,
        section_label=str(body.get("section_label", "Body")),
        original_text=str(body.get("original_text", "")),
        proposed_text=str(body.get("proposed_text", "")),
        rationale=body.get("rationale"),
    )


@router.post("/contracts/{contract_id}/redlines/{redline_id}/decide")
def decide_contract_redline(
    contract_id: uuid.UUID,
    redline_id: uuid.UUID,
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.decide_redline(
        get_ctx(request), p, contract_id, redline_id, str(body.get("decision", ""))
    )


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
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_share_link(
        get_ctx(request),
        p,
        contract_id,
        recipient_email=str(body["recipient_email"]),
        recipient_name=str(body["recipient_name"]),
        permission=str(body.get("permission", "comment")),
        expires_in_days=int(body.get("expires_in_days", 7)),
        password=body.get("password"),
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
    body: dict[str, Any] | None = None,
    request: Request = None,  # type: ignore[assignment]
) -> dict[str, Any]:
    pw = (body or {}).get("password")
    return enterprise.access_shared_contract(get_ctx(request), token, pw)


@router.post("/contract-shares/{token}/comments", status_code=201)
def external_share_add_comment(
    token: str, body: dict[str, Any], request: Request
) -> dict[str, Any]:
    return enterprise.external_share_comment(
        get_ctx(request), token, str(body.get("body", "")), body.get("password")
    )


@router.post("/contract-shares/{token}/redlines", status_code=201)
def external_share_add_redline(
    token: str, body: dict[str, Any], request: Request
) -> dict[str, Any]:
    return enterprise.external_share_redline(
        get_ctx(request),
        token,
        section_label=str(body.get("section_label", "Body")),
        original_text=str(body.get("original_text", "")),
        proposed_text=str(body.get("proposed_text", "")),
        rationale=body.get("rationale"),
        password=body.get("password"),
    )


@router.post("/contracts/{contract_id}/extend")
def extend_contract(
    contract_id: uuid.UUID,
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.extend_contract(
        get_ctx(request),
        p,
        contract_id,
        extension_days=int(body.get("extension_days", 0)),
        reason=body.get("reason"),
    )


@router.post("/contracts/{contract_id}/letters/{kind}")
def generate_contract_letter(
    contract_id: uuid.UUID,
    kind: str,
    body: dict[str, Any] | None = None,
    fmt: str = Query("pdf"),
    request: Request = None,  # type: ignore[assignment]
    p: Principal = Depends(get_principal),
) -> Response:
    reason = str((body or {}).get("reason", ""))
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
    body: dict[str, Any] | None = None,
    request: Request = None,  # type: ignore[assignment]
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    text = (body or {}).get("text")
    return enterprise.ai_simplify_language(get_ctx(request), p, contract_id, text)


@router.post("/contracts/{contract_id}/witness-attest")
def attest_contract_witness(
    contract_id: uuid.UUID,
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.attest_witness(
        get_ctx(request),
        p,
        contract_id,
        witness_name=str(body.get("witness_name", "")),
        witness_email=str(body.get("witness_email", "")),
        statement=str(body.get("statement", "")),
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
    body: dict[str, Any],
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_negotiation_round(
        get_ctx(request),
        p,
        contract_id,
        title=str(body.get("title", "")),
    )


@router.post("/contracts/{contract_id}/negotiation-rounds/{round_no}/close")
def close_negotiation_round(
    contract_id: uuid.UUID,
    round_no: int,
    request: Request,
    body: dict[str, Any] | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    payload = body or {}
    return enterprise.close_negotiation_round(
        get_ctx(request),
        p,
        contract_id,
        round_no,
        summary=payload.get("summary"),
    )


_COLLAB_ROOMS: dict[str, list[tuple[WebSocket, str]]] = {}


@router.websocket("/contracts/{contract_id}/collab")
async def contract_collab_ws(
    websocket: WebSocket,
    contract_id: uuid.UUID,
    token: str = Query(...),
) -> None:
    """Real-time collaborative presence and live draft sync scoped by tenant and contract."""
    from trust.platform.identity.auth import authenticate_bearer_token

    ctx = websocket.app.state.ctx
    try:
        p = authenticate_bearer_token(ctx, token, f"ws-{contract_id}")
        service.get_contract(ctx, p, contract_id)
    except Exception:  # noqa: BLE001 - reject unauthorized or cross-tenant WS connections
        await websocket.close(code=4403)
        return

    await websocket.accept()
    room_key = f"{p.tenant_id}:{contract_id}"
    room = _COLLAB_ROOMS.setdefault(room_key, [])
    uid = str(p.user_id)
    room.append((websocket, uid))

    async def broadcast(payload: dict[str, Any], *, skip: WebSocket | None = None) -> None:
        import logging

        for peer, _ in list(room):
            if peer is skip:
                continue
            try:
                await peer.send_json(payload)
            except Exception:  # noqa: BLE001 - drop stale peer silently
                logging.getLogger("trust.contracts").debug("collab peer send failed", exc_info=True)

    await broadcast({"type": "presence", "active_users": [u for _, u in room]})
    try:
        while True:
            msg = await websocket.receive_json()
            if isinstance(msg, dict) and msg.get("type") == "draft_sync":
                await broadcast(
                    {
                        "type": "draft_sync",
                        "user_id": uid,
                        "body_text": str(msg.get("body_text", ""))[:200_000],
                        "rich_html": str(msg.get("rich_html", ""))[:250_000],
                    },
                    skip=websocket,
                )
    except WebSocketDisconnect:
        pass
    finally:
        if room_key in _COLLAB_ROOMS:
            _COLLAB_ROOMS[room_key] = [
                (w, u) for w, u in _COLLAB_ROOMS[room_key] if w is not websocket
            ]
            await broadcast(
                {"type": "presence", "active_users": [u for _, u in _COLLAB_ROOMS[room_key]]}
            )
