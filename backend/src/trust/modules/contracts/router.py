"""Contracts HTTP API (/api/v1/contracts*, /api/v1/contract-templates*, /api/v1/clause-library*)."""

from __future__ import annotations

import uuid
from datetime import date
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile
from pydantic import BaseModel, EmailStr, Field

from trust.modules.contracts import execution, service, templates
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


class ApprovalStageSpec(BaseModel):
    stage_name: str = Field(min_length=2, max_length=100)
    required_role: str = Field(min_length=2, max_length=80)


class TransitionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)
    stages: list[ApprovalStageSpec] | None = Field(default=None, max_length=5)


class ApprovalDecisionIn(BaseModel):
    decision: str
    comment: str | None = Field(default=None, max_length=1000)


class SignerIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    role: str = Field(default="signer", max_length=80)


class SendSignatureIn(BaseModel):
    signers: list[SignerIn] | None = Field(default=None, max_length=10)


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
    file: UploadFile = File(...),  # noqa: B008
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
    return service.add_comment(get_ctx(request), p, contract_id, body.body)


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
        get_ctx(request), p, contract_id, decision=body.decision, comment=body.comment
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
    return execution.send_for_signature(get_ctx(request), p, contract_id, signers)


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
        get_ctx(request), p, contract_id, action, reason=body.reason, stages=stages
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
