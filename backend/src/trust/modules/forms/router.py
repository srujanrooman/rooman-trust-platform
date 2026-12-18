"""Step 16.7: Forms HTTP API (/api/v1/forms*, /api/v1/form-submissions*, /api/v1/form-attachments*)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field

from trust.modules.forms import (
    ai_gen,
    analytics,
    attachments,
    enterprise,
    payments,
    portal,
    prefill,
    quizzes,
    retention,
    service,
    submissions,
)
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal
from trust.shared.files import PayloadTooLarge

router = APIRouter(prefix="/api/v1", tags=["forms"])


# ------------------------------------------------------------------ schemas


class FormCreate(BaseModel):
    key: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    category: str = Field(default="general", min_length=1, max_length=60)
    audience: str = Field(default="internal", max_length=20)
    is_template: bool = False
    schema_def: dict[str, Any] = Field(alias="schema")

    model_config = {"populate_by_name": True}


class FormUpdate(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    category: str | None = Field(default=None, min_length=1, max_length=60)
    audience: str | None = Field(default=None, max_length=20)
    settings: dict[str, Any] | None = None


class PublicLinkIn(BaseModel):
    embed_enabled: bool = True
    allowed_origins: list[str] | None = None


class PublicSubmissionIn(BaseModel):
    answers: dict[str, Any]
    respondent_email: str | None = Field(default=None, max_length=320)
    metadata: dict[str, Any] | None = None
    client_submission_id: str | None = Field(default=None, max_length=128)
    started_at: datetime | None = None


class AssignIn(BaseModel):
    assignee_id: uuid.UUID | None = None


class DelegateStageIn(BaseModel):
    to_user_id: uuid.UUID


class CommentIn(BaseModel):
    body: str = Field(min_length=1, max_length=2000)
    is_internal: bool = True


class WebhookCreateIn(BaseModel):
    url: str = Field(min_length=8, max_length=512)
    events: list[str] | None = None


class KanbanMoveIn(BaseModel):
    to_status: str
    reason: str | None = Field(default=None, max_length=1000)


class ReportCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    report_type: str = "list"
    form_id: uuid.UUID | None = None
    filters: dict[str, Any] | None = None
    group_by: str | None = None
    schedule_cron: str | None = None
    recipients: list[str] | None = None


class ReportRunIn(BaseModel):
    deliver_email: bool = False


class RetentionPurgeIn(BaseModel):
    retention_days: int = Field(default=365, ge=0, le=36500)
    dry_run: bool = True
    form_id: uuid.UUID | None = None


class AiFormGenerateIn(BaseModel):
    prompt: str = Field(min_length=3, max_length=4000)
    title: str | None = Field(default=None, max_length=200)
    create_draft: bool = False


class FormSchemaIn(BaseModel):
    schema_def: dict[str, Any] = Field(alias="schema")

    model_config = {"populate_by_name": True}


class FormPublishIn(BaseModel):
    version_no: int | None = Field(default=None, ge=1)


class FormCloneIn(BaseModel):
    key: str = Field(min_length=2, max_length=80)
    title: str = Field(min_length=2, max_length=200)
    audience: str | None = Field(default=None, max_length=20)


class SubmissionCreateIn(BaseModel):
    answers: dict[str, Any] | None = None
    vendor_id: uuid.UUID | None = None
    client_submission_id: str | None = Field(default=None, max_length=128)


class SubmissionAnswersIn(BaseModel):
    answers: dict[str, Any]


class SubmissionSubmitIn(BaseModel):
    answers: dict[str, Any] | None = None


class SubmissionReviewIn(BaseModel):
    decision: str = Field(min_length=2, max_length=30)
    reason: str | None = Field(default=None, max_length=1000)


# ------------------------------------------------------------------ forms & versions


@router.post("/forms", status_code=201)
def create_form(
    body: FormCreate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.create_form(
        get_ctx(request),
        p,
        key=body.key,
        title=body.title,
        schema=body.schema_def,
        description=body.description,
        category=body.category,
        audience=body.audience,
        is_template=body.is_template,
    )


@router.get("/forms")
def list_forms(
    request: Request,
    status: str | None = Query(default=None, max_length=20),
    category: str | None = Query(default=None, max_length=60),
    is_template: bool | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": service.list_forms(
            get_ctx(request),
            p,
            status=status,
            category=category,
            is_template=is_template,
            limit=limit,
            offset=offset,
        )
    }


@router.get("/forms/{form_id}")
def get_form(
    form_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.get_form(get_ctx(request), p, form_id)


@router.patch("/forms/{form_id}")
def update_form(
    form_id: uuid.UUID,
    body: FormUpdate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.update_form(
        get_ctx(request),
        p,
        form_id,
        title=body.title,
        description=body.description,
        category=body.category,
        audience=body.audience,
        settings=body.settings,
    )


@router.put("/forms/{form_id}/draft")
def save_draft_version(
    form_id: uuid.UUID,
    body: FormSchemaIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.save_draft_version(get_ctx(request), p, form_id, schema=body.schema_def)


@router.post("/forms/{form_id}/versions", status_code=201)
def create_new_version(
    form_id: uuid.UUID,
    body: FormSchemaIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.create_new_version(get_ctx(request), p, form_id, schema=body.schema_def)


@router.post("/forms/{form_id}/publish")
def publish_form(
    form_id: uuid.UUID,
    request: Request,
    body: FormPublishIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.publish_form(
        get_ctx(request), p, form_id, version_no=body.version_no if body else None
    )


@router.post("/forms/{form_id}/archive")
def archive_form(
    form_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.archive_form(get_ctx(request), p, form_id)


@router.post("/forms/{form_id}/clone", status_code=201)
def clone_from_template(
    form_id: uuid.UUID,
    body: FormCloneIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.clone_from_template(
        get_ctx(request), p, form_id, key=body.key, title=body.title, audience=body.audience
    )


# ------------------------------------------------------------------ submissions & review


@router.post("/forms/{form_id}/submissions", status_code=201)
def create_submission(
    form_id: uuid.UUID,
    request: Request,
    body: SubmissionCreateIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return submissions.create_submission(
        get_ctx(request),
        p,
        form_id,
        answers=body.answers if body else None,
        vendor_id=body.vendor_id if body else None,
        client_submission_id=body.client_submission_id if body else None,
    )


@router.get("/form-submissions")
def list_submissions(
    request: Request,
    form_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=30),
    vendor_id: uuid.UUID | None = Query(default=None),
    assigned_to: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=200),
    sort_by: str = Query(default="created_at"),
    sort_dir: str = Query(default="desc"),
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": submissions.list_submissions(
            get_ctx(request),
            p,
            form_id=form_id,
            status=status,
            vendor_id=vendor_id,
            assigned_to=assigned_to,
            q=q,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            offset=offset,
        )
    }


@router.get("/form-submissions/export.csv")
def export_submissions_csv(
    request: Request,
    form_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=30),
    q: str | None = Query(default=None, max_length=200),
    p: Principal = Depends(get_principal),
) -> Response:
    data = enterprise.export_submissions_csv(
        get_ctx(request), p, form_id=form_id, status=status, q=q
    )
    return Response(
        data,
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="form-submissions.csv"'},
    )


@router.get("/form-submissions/{submission_id}")
def get_submission(
    submission_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return submissions.get_submission(get_ctx(request), p, submission_id)


@router.put("/form-submissions/{submission_id}/draft")
def update_submission_draft(
    submission_id: uuid.UUID,
    body: SubmissionAnswersIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return submissions.update_submission_draft(
        get_ctx(request), p, submission_id, answers=body.answers
    )


@router.post("/form-submissions/{submission_id}/submit")
def submit_submission(
    submission_id: uuid.UUID,
    request: Request,
    body: SubmissionSubmitIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return submissions.submit_submission(
        get_ctx(request), p, submission_id, answers=body.answers if body else None
    )


@router.post("/form-submissions/{submission_id}/review")
def review_submission(
    submission_id: uuid.UUID,
    body: SubmissionReviewIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return submissions.review_submission(
        get_ctx(request), p, submission_id, decision=body.decision, reason=body.reason
    )


# ------------------------------------------------------------------ attachments


@router.post("/form-submissions/{submission_id}/attachments", status_code=201)
async def upload_attachment(
    submission_id: uuid.UUID,
    request: Request,
    field_key: str = Form(..., max_length=80),
    file: UploadFile = File(...),  # noqa: B008
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    limit = ctx.settings.max_upload_bytes
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise PayloadTooLarge(f"file exceeds {limit} bytes")
    return attachments.upload_attachment(
        ctx, p, submission_id, field_key=field_key, filename=file.filename, data=data
    )


@router.get("/form-submissions/{submission_id}/attachments")
def list_attachments(
    submission_id: uuid.UUID,
    request: Request,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": attachments.list_attachments(
            get_ctx(request), p, submission_id, limit=limit, offset=offset
        )
    }


@router.get("/form-attachments/quarantined")
def list_stuck_quarantined_attachments(
    request: Request,
    older_than_minutes: int = Query(default=60, ge=1),
    limit: int = Query(default=100, ge=1, le=100),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "items": attachments.list_stuck_quarantined_attachments(
            get_ctx(request), p, older_than_minutes=older_than_minutes, limit=limit
        )
    }


@router.get("/form-attachments/{attachment_id}")
def get_attachment(
    attachment_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return attachments.get_attachment(get_ctx(request), p, attachment_id)


@router.get("/form-attachments/{attachment_id}/download")
def download_attachment(
    attachment_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> Response:
    meta, data = attachments.download_attachment(get_ctx(request), p, attachment_id)
    return Response(
        data,
        media_type=meta["content_type"],
        headers={
            "Content-Disposition": f'attachment; filename="{meta["filename"]}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/form-attachments/{attachment_id}/retry-scan")
def retry_attachment_scan(
    attachment_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return attachments.retry_attachment_scan(get_ctx(request), p, attachment_id)


# ------------------------------------------------------------------ enterprise: public, exports, assign, comments, webhooks


@router.post("/forms/{form_id}/public-link")
def enable_public_link(
    form_id: uuid.UUID,
    request: Request,
    body: PublicLinkIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.enable_public_link(
        get_ctx(request),
        p,
        form_id,
        embed_enabled=body.embed_enabled if body else True,
        allowed_origins=body.allowed_origins if body else None,
    )


@router.delete("/forms/{form_id}/public-link")
def disable_public_link(
    form_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.disable_public_link(get_ctx(request), p, form_id)


@router.get("/public/forms/{token}")
def get_public_form(
    token: str,
    request: Request,
    prefill_token: str | None = Query(default=None, alias="prefill"),
) -> dict[str, Any]:
    return enterprise.get_public_form(get_ctx(request), token, prefill_token=prefill_token)


@router.post("/public/forms/{token}/submissions", status_code=201)
def submit_public_form(token: str, body: PublicSubmissionIn, request: Request) -> dict[str, Any]:
    return enterprise.submit_public_form(
        get_ctx(request),
        token,
        answers=body.answers,
        respondent_email=body.respondent_email,
        metadata=body.metadata,
        client_submission_id=body.client_submission_id,
        started_at=body.started_at,
    )


@router.get("/forms/{form_id}/export.pdf")
def export_form_pdf(
    form_id: uuid.UUID,
    request: Request,
    version_no: int | None = None,
    p: Principal = Depends(get_principal),
) -> Response:
    data = enterprise.export_form_pdf(get_ctx(request), p, form_id, version_no=version_no)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="form-{form_id}.pdf"'},
    )


@router.get("/form-submissions/{submission_id}/export.pdf")
def export_submission_pdf(
    submission_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> Response:
    data = enterprise.export_submission_pdf(get_ctx(request), p, submission_id)
    return Response(
        data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="submission-{submission_id}.pdf"'},
    )


@router.post("/form-submissions/{submission_id}/assign")
def assign_submission(
    submission_id: uuid.UUID,
    body: AssignIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.assign_submission(
        get_ctx(request), p, submission_id, assignee_id=body.assignee_id
    )


@router.post("/form-submissions/{submission_id}/approvals/{stage_no}/delegate")
def delegate_approval_stage(
    submission_id: uuid.UUID,
    stage_no: int,
    body: DelegateStageIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.delegate_approval_stage(
        get_ctx(request), p, submission_id, stage_no, to_user_id=body.to_user_id
    )


@router.post("/form-submissions/{submission_id}/comments", status_code=201)
def add_submission_comment(
    submission_id: uuid.UUID,
    body: CommentIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.add_submission_comment(
        get_ctx(request), p, submission_id, body=body.body, is_internal=body.is_internal
    )


@router.get("/form-submissions/{submission_id}/comments")
def list_submission_comments(
    submission_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": enterprise.list_submission_comments(get_ctx(request), p, submission_id)}


@router.post("/forms/{form_id}/webhooks", status_code=201)
def create_webhook(
    form_id: uuid.UUID,
    body: WebhookCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_webhook(get_ctx(request), p, form_id, url=body.url, events=body.events)


@router.get("/forms/{form_id}/webhooks")
def list_webhooks(
    form_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": enterprise.list_webhooks(get_ctx(request), p, form_id)}


@router.get("/forms/{form_id}/webhook-deliveries")
def list_webhook_deliveries(
    form_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": enterprise.list_webhook_deliveries(get_ctx(request), p, form_id)}


@router.post("/form-webhooks/{delivery_id}/retry")
def retry_webhook_delivery(
    delivery_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.retry_webhook_delivery(get_ctx(request), p, delivery_id)


# ------------------------------------------------------------------ slice 2: analytics, kanban, reports, retention, AI gen


@router.get("/forms-analytics")
def get_forms_analytics(
    request: Request,
    form_id: uuid.UUID | None = Query(default=None),
    days: int = Query(default=30, ge=1, le=365),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return analytics.get_forms_analytics(get_ctx(request), p, form_id=form_id, days=days)


@router.post("/form-submissions/{submission_id}/kanban")
def move_submission_kanban_stage(
    submission_id: uuid.UUID,
    body: KanbanMoveIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return analytics.move_submission_kanban_stage(
        get_ctx(request), p, submission_id, to_status=body.to_status, reason=body.reason
    )


@router.post("/form-reports", status_code=201)
def create_form_report(
    body: ReportCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return analytics.create_form_report(
        get_ctx(request),
        p,
        name=body.name,
        report_type=body.report_type,
        form_id=body.form_id,
        filters=body.filters,
        group_by=body.group_by,
        schedule_cron=body.schedule_cron,
        recipients=body.recipients,
    )


@router.get("/form-reports")
def list_form_reports(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": analytics.list_form_reports(get_ctx(request), p)}


@router.post("/form-reports/{report_id}/run")
def run_form_report(
    report_id: uuid.UUID,
    request: Request,
    body: ReportRunIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return analytics.run_form_report(
        get_ctx(request), p, report_id, deliver_email=body.deliver_email if body else False
    )


@router.post("/forms/retention/assess-purge")
def assess_and_purge_forms(
    request: Request,
    body: RetentionPurgeIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    b = body or RetentionPurgeIn()
    return retention.assess_and_purge_form_submissions(
        get_ctx(request),
        p,
        retention_days=b.retention_days,
        dry_run=b.dry_run,
        form_id=b.form_id,
    )


@router.post("/forms/ai/generate")
def ai_generate_form(
    body: AiFormGenerateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return ai_gen.generate_form_from_prompt(
        get_ctx(request),
        p,
        prompt=body.prompt,
        title=body.title,
        create_draft=body.create_draft,
    )


@router.post("/forms/ai/extract-document")
async def ai_extract_document(
    request: Request,
    file: Annotated[UploadFile, File()],
    create_draft: Annotated[bool, Form()] = False,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    raw = await file.read()
    if len(raw) > get_ctx(request).settings.max_upload_bytes:
        raise PayloadTooLarge("document exceeds maximum upload size")
    return ai_gen.extract_form_from_document(
        get_ctx(request),
        p,
        filename=file.filename or "document.txt",
        content_bytes=raw,
        create_draft=create_draft,
    )


# ------------------------------------------------------------------ Slice 3: payments, prefill, quizzes, portal


class OrderLineItemIn(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=160)
    quantity: int = Field(default=1, ge=1, le=10_000)
    unit_amount_minor: int = Field(ge=0)


class OrderCreateIn(BaseModel):
    line_items: list[OrderLineItemIn] = Field(min_length=1)
    currency: str = Field(default="INR", min_length=3, max_length=8)
    provider: str = Field(default="mock_local", max_length=40)
    idempotency_key: str | None = Field(default=None, max_length=128)
    submission_id: uuid.UUID | None = None


class CheckoutIn(BaseModel):
    outcome: str = Field(default="paid", max_length=24)


@router.post("/forms/{form_id}/orders", status_code=201)
def create_form_order(
    form_id: uuid.UUID,
    body: OrderCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return payments.create_order(
        get_ctx(request),
        p,
        form_id,
        line_items=[item.model_dump() for item in body.line_items],
        currency=body.currency,
        provider=body.provider,
        idempotency_key=body.idempotency_key,
        submission_id=body.submission_id,
    )


@router.get("/forms/{form_id}/orders")
def list_form_orders(
    form_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": payments.list_orders(get_ctx(request), p, form_id)}


@router.get("/form-orders/{order_id}")
def get_form_order(
    order_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return payments.get_order(get_ctx(request), p, order_id)


@router.post("/form-orders/{order_id}/checkout")
def checkout_form_order(
    order_id: uuid.UUID,
    request: Request,
    body: CheckoutIn | None = None,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return payments.checkout_order(
        get_ctx(request), p, order_id, outcome=body.outcome if body else "paid"
    )


@router.post("/form-orders/{order_id}/reconcile")
def reconcile_form_order(
    order_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return payments.reconcile_order(get_ctx(request), p, order_id)


@router.post("/payment-webhooks/{provider}")
async def payment_webhook(
    provider: str,
    request: Request,
    x_rooman_payment_signature: str | None = Header(
        default=None, alias="X-Rooman-Payment-Signature"
    ),
) -> dict[str, Any]:
    raw_body = await request.body()
    return payments.handle_payment_webhook(
        get_ctx(request), provider, raw_body, x_rooman_payment_signature
    )


class PrefillTokenIn(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    ttl_seconds: int = Field(default=3600, ge=60, le=86400)


@router.get("/forms/{form_id}/prefill")
def get_dynamic_prefill(
    form_id: uuid.UUID,
    request: Request,
    vendor_id: uuid.UUID | None = Query(default=None),
    contract_id: uuid.UUID | None = Query(default=None),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {
        "values": prefill.resolve_dynamic_prefill(
            get_ctx(request), p, form_id, vendor_id=vendor_id, contract_id=contract_id
        )
    }


@router.post("/forms/{form_id}/prefill-token", status_code=201)
def create_prefill_token(
    form_id: uuid.UUID,
    body: PrefillTokenIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    from trust.modules.forms._common import check_perm, scope_form
    from trust.shared.db import tenant_session

    ctx = get_ctx(request)
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        scope_form(db, p, form_id)
    token = prefill.sign_prefill_token(
        p.tenant_id, form_id, body.values, ttl_seconds=body.ttl_seconds
    )
    return {"prefill_token": token}


@router.get("/forms/{form_id}/quiz-attempts")
def list_form_quiz_attempts(
    form_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": quizzes.list_quiz_attempts(get_ctx(request), p, form_id)}


class PortalConfigIn(BaseModel):
    portal_slug: str = Field(min_length=3, max_length=80)
    brand_name: str = Field(min_length=1, max_length=160)
    logo_url: str | None = Field(default=None, max_length=512)
    primary_color: str = Field(default="#2D7A3E", max_length=16)
    accent_color: str = Field(default="#1E3A5F", max_length=16)
    custom_domain: str | None = Field(default=None, max_length=255)
    published: bool = False


@router.get("/forms-portal")
def get_forms_portal(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"portal": portal.get_portal_config(get_ctx(request), p)}


@router.put("/forms-portal")
def upsert_forms_portal(
    body: PortalConfigIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return portal.upsert_portal_config(
        get_ctx(request),
        p,
        portal_slug=body.portal_slug,
        brand_name=body.brand_name,
        logo_url=body.logo_url,
        primary_color=body.primary_color,
        accent_color=body.accent_color,
        custom_domain=body.custom_domain,
        published=body.published,
    )


@router.post("/forms-portal/verify-domain")
def verify_forms_portal_domain(
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return portal.verify_portal_domain(get_ctx(request), p)


@router.get("/public/portal/{portal_slug}")
def get_public_forms_portal(portal_slug: str, request: Request) -> dict[str, Any]:
    return portal.get_public_portal(get_ctx(request), portal_slug)
