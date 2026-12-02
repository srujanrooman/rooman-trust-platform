"""Vendor onboarding HTTP API (/api/v1/vendors/*).

Permission checks live in the service (they depend on whether the caller is an internal or an
external vendor user); every route still requires an authenticated principal.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, EmailStr, Field

from trust.modules.vendors import service
from trust.platform.authorization.policy import Principal
from trust.platform.identity.auth import get_ctx, get_principal
from trust.shared.errors import ValidationFailed

router = APIRouter(prefix="/api/v1", tags=["vendors"])


class VendorCreate(BaseModel):
    legal_name: str = Field(min_length=2, max_length=300)
    display_name: str | None = Field(default=None, max_length=300)
    category: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    contact_name: str = Field(min_length=1, max_length=200)
    contact_email: EmailStr
    contact_phone: str | None = Field(default=None, max_length=40)


class VendorUpdate(BaseModel):
    legal_name: str | None = Field(default=None, min_length=2, max_length=300)
    display_name: str | None = Field(default=None, max_length=300)
    category: str | None = Field(default=None, max_length=100)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    tax_id: str | None = Field(default=None, max_length=40)


class ChecklistDecision(BaseModel):
    status: str
    note: str | None = Field(default=None, max_length=1000)


class TransitionIn(BaseModel):
    reason: str | None = Field(default=None, max_length=1000)
    risk_tier: str | None = None


class ReviewIn(BaseModel):
    decision: str


@router.get("/vendors/dashboard")
def dashboard(request: Request, p: Principal = Depends(get_principal)) -> dict[str, Any]:
    return service.dashboard(get_ctx(request), p)


@router.get("/vendors")
def list_vendors(
    request: Request,
    status: str | None = Query(None, max_length=30),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": service.list_vendors(get_ctx(request), p, status)}


@router.post("/vendors", status_code=201)
def create_vendor(
    body: VendorCreate, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    data = service.VendorInput(
        body.legal_name,
        body.display_name,
        body.category,
        body.country,
        body.contact_name,
        str(body.contact_email),
        body.contact_phone,
    )
    return service.create_vendor(get_ctx(request), p, data)


@router.get("/vendors/{vendor_id}")
def get_vendor(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return service.get_vendor(get_ctx(request), p, vendor_id)


@router.put("/vendors/{vendor_id}")
def update_vendor(
    vendor_id: uuid.UUID,
    body: VendorUpdate,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    fields = body.model_dump(exclude={"tax_id"}, exclude_none=True)
    return service.update_vendor(get_ctx(request), p, vendor_id, fields, body.tax_id)


@router.post("/vendors/{vendor_id}/invite")
def invite(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return service.invite_vendor(get_ctx(request), p, vendor_id)


@router.get("/vendors/{vendor_id}/gaps")
def gaps(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return service.gaps(get_ctx(request), p, vendor_id)


@router.post("/vendors/{vendor_id}/documents", status_code=201)
async def upload_document(
    vendor_id: uuid.UUID,
    request: Request,
    doc_type: str = Form(..., max_length=60),
    file: UploadFile = File(...),  # noqa: B008
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    ctx = get_ctx(request)
    limit = ctx.settings.max_upload_bytes
    data = await file.read(limit + 1)  # never buffer more than limit+1 bytes
    if len(data) > limit:
        raise ValidationFailed("file is too large", code="PAYLOAD_TOO_LARGE")
    return service.upload_document(ctx, p, vendor_id, doc_type, file.filename, data)


@router.get("/vendors/{vendor_id}/documents")
def list_documents(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": service.list_documents(get_ctx(request), p, vendor_id)}


@router.get("/vendors/{vendor_id}/documents/{doc_id}/download")
def download_document(
    vendor_id: uuid.UUID,
    doc_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> Response:
    data, name, content_type = service.download_document(get_ctx(request), p, vendor_id, doc_id)
    return Response(
        data,
        media_type=content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.put("/vendors/{vendor_id}/checklist/{key}")
def verify_item(
    vendor_id: uuid.UUID,
    key: str,
    body: ChecklistDecision,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.verify_checklist(get_ctx(request), p, vendor_id, key, body.status, body.note)


@router.post("/vendors/{vendor_id}/onboarding/{action}")
def onboarding_action(
    vendor_id: uuid.UUID,
    action: str,
    body: TransitionIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.transition(get_ctx(request), p, vendor_id, action, body.reason, body.risk_tier)


@router.get("/vendors/{vendor_id}/ai-suggestions")
def suggestions(
    vendor_id: uuid.UUID,
    request: Request,
    status: str | None = Query(None, max_length=20),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return {"items": service.list_suggestions(get_ctx(request), p, vendor_id, status)}


@router.post("/ai-suggestions/{suggestion_id}/review")
def review(
    suggestion_id: uuid.UUID,
    body: ReviewIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return service.review_suggestion(get_ctx(request), p, suggestion_id, body.decision)


@router.post("/vendors/{vendor_id}/risk-assessment")
def risk_assessment(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return service.assess_risk(get_ctx(request), p, vendor_id)
