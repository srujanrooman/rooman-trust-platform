"""Step 16.7: Forms HTTP API (/api/v1/forms*, /api/v1/form-submissions*, /api/v1/form-attachments*)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field

from trust.modules.forms import attachments, service, submissions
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
    )


@router.get("/form-submissions")
def list_submissions(
    request: Request,
    form_id: uuid.UUID | None = Query(default=None),
    status: str | None = Query(default=None, max_length=30),
    vendor_id: uuid.UUID | None = Query(default=None),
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
            limit=limit,
            offset=offset,
        )
    }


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
