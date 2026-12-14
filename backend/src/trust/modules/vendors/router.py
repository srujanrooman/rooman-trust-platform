"""Vendor onboarding HTTP API (/api/v1/vendors/*).

Permission checks live in the service (they depend on whether the caller is an internal or an
external vendor user); every route still requires an authenticated principal.
"""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile
from pydantic import BaseModel, EmailStr, Field

from trust.modules.vendors import enterprise, service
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


class BulkImportIn(BaseModel):
    csv_text: str = Field(min_length=1, max_length=250_000)


class ContactIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    email: EmailStr
    phone: str | None = Field(default=None, max_length=40)
    is_primary: bool = False


class OffboardIn(BaseModel):
    reason: str = Field(min_length=5, max_length=1000)


class AssessmentCreateIn(BaseModel):
    domain: str = Field(min_length=2, max_length=32)
    title: str = Field(min_length=2, max_length=200)
    form_id: uuid.UUID | None = None
    due_on: date | None = None


class AssessmentReviewIn(BaseModel):
    decision: str
    comment: str | None = Field(default=None, max_length=1000)
    submission_id: uuid.UUID | None = None


class RiskConfigIn(BaseModel):
    security_weight: float = Field(ge=0.0, le=1.0)
    privacy_weight: float = Field(ge=0.0, le=1.0)
    legal_weight: float = Field(ge=0.0, le=1.0)
    financial_weight: float = Field(ge=0.0, le=1.0)
    operational_weight: float = Field(ge=0.0, le=1.0)


class EnterpriseRiskIn(BaseModel):
    likelihood: int = Field(default=3, ge=1, le=5)
    impact: int = Field(default=3, ge=1, le=5)
    category_scores: dict[str, int] | None = None
    reassessment_interval_days: int | None = Field(default=None, ge=30, le=730)


class RiskAcceptIn(BaseModel):
    assessment_id: uuid.UUID
    justification: str = Field(min_length=10, max_length=1000)


class RemediationCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    category: str = Field(default="security", max_length=32)
    severity: str = Field(default="medium", max_length=16)
    due_on: date | None = None
    mitigation_note: str | None = Field(default=None, max_length=1000)


class RemediationUpdateIn(BaseModel):
    status: str
    mitigation_note: str | None = Field(default=None, max_length=1000)


class IncidentCreateIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    severity: str = Field(default="medium", max_length=16)
    sla_breach: bool = False
    summary: str | None = Field(default=None, max_length=2000)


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


@router.get("/vendors/search")
def search_vendors(
    request: Request,
    q: str | None = Query(None, max_length=120),
    status: str | None = Query(None, max_length=30),
    risk_tier: str | None = Query(None, max_length=16),
    category: str | None = Query(None, max_length=100),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.search_vendors(
        get_ctx(request),
        p,
        q=q,
        status=status,
        risk_tier=risk_tier,
        category=category,
        limit=limit,
        offset=offset,
    )


@router.get("/vendors/duplicates")
def find_duplicates(
    request: Request,
    legal_name: str = Query(..., min_length=2, max_length=300),
    tax_id: str | None = Query(None, max_length=40),
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.find_duplicate_vendors(
        get_ctx(request), p, legal_name=legal_name, tax_id=tax_id
    )


@router.post("/vendors/import")
def bulk_import(
    body: BulkImportIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.bulk_import_vendors_csv(get_ctx(request), p, csv_text=body.csv_text)


@router.get("/vendors/export")
def export_csv(request: Request, p: Principal = Depends(get_principal)) -> Response:
    data = enterprise.export_vendors_csv(get_ctx(request), p)
    return Response(
        content=data,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="vendors-export.csv"'},
    )


@router.get("/vendors/risk-config")
def get_risk_config(request: Request, p: Principal = Depends(get_principal)) -> dict[str, float]:
    return enterprise.get_risk_config(get_ctx(request), p)


@router.put("/vendors/risk-config")
def update_risk_config(
    body: RiskConfigIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, float]:
    return enterprise.update_risk_config(
        get_ctx(request),
        p,
        security_weight=body.security_weight,
        privacy_weight=body.privacy_weight,
        legal_weight=body.legal_weight,
        financial_weight=body.financial_weight,
        operational_weight=body.operational_weight,
    )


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


@router.post("/vendors/{vendor_id}/enterprise-risk")
def enterprise_risk(
    vendor_id: uuid.UUID,
    body: EnterpriseRiskIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.run_enterprise_risk_assessment(
        get_ctx(request),
        p,
        vendor_id,
        likelihood=body.likelihood,
        impact=body.impact,
        category_scores=body.category_scores,
        reassessment_interval_days=body.reassessment_interval_days,
    )


@router.post("/vendors/{vendor_id}/risk-accept")
def accept_risk(
    vendor_id: uuid.UUID,
    body: RiskAcceptIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.accept_vendor_risk(
        get_ctx(request),
        p,
        vendor_id,
        assessment_id=body.assessment_id,
        justification=body.justification,
    )


@router.get("/vendors/{vendor_id}/contacts")
def list_contacts(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return {"items": enterprise.list_contacts(get_ctx(request), p, vendor_id)}


@router.post("/vendors/{vendor_id}/contacts", status_code=201)
def add_contact(
    vendor_id: uuid.UUID,
    body: ContactIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.add_contact(
        get_ctx(request),
        p,
        vendor_id,
        name=body.name,
        email=body.email,
        phone=body.phone,
        is_primary=body.is_primary,
    )


@router.delete("/vendors/{vendor_id}/contacts/{contact_id}")
def delete_contact(
    vendor_id: uuid.UUID,
    contact_id: uuid.UUID,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.delete_contact(get_ctx(request), p, vendor_id, contact_id)


@router.post("/vendors/{vendor_id}/offboard")
def offboard_vendor(
    vendor_id: uuid.UUID,
    body: OffboardIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.offboard_vendor(get_ctx(request), p, vendor_id, reason=body.reason)


@router.get("/vendors/{vendor_id}/timeline")
def vendor_timeline(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.get_vendor_timeline(get_ctx(request), p, vendor_id)


@router.get("/vendors/{vendor_id}/assessments")
def list_assessments(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.list_assessments(get_ctx(request), p, vendor_id)


@router.post("/vendors/{vendor_id}/assessments", status_code=201)
def assign_assessment(
    vendor_id: uuid.UUID,
    body: AssessmentCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.assign_assessment(
        get_ctx(request),
        p,
        vendor_id,
        domain=body.domain,
        title=body.title,
        form_id=body.form_id,
        due_on=body.due_on,
    )


@router.post("/vendors/{vendor_id}/assessments/{assessment_id}/review")
def review_assessment(
    vendor_id: uuid.UUID,
    assessment_id: uuid.UUID,
    body: AssessmentReviewIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.review_assessment(
        get_ctx(request),
        p,
        vendor_id,
        assessment_id,
        decision=body.decision,
        comment=body.comment,
        submission_id=body.submission_id,
    )


@router.get("/vendors/{vendor_id}/remediations")
def list_remediations(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.list_remediations(get_ctx(request), p, vendor_id)


@router.post("/vendors/{vendor_id}/remediations", status_code=201)
def create_remediation(
    vendor_id: uuid.UUID,
    body: RemediationCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_remediation(
        get_ctx(request),
        p,
        vendor_id,
        title=body.title,
        category=body.category,
        severity=body.severity,
        due_on=body.due_on,
        mitigation_note=body.mitigation_note,
    )


@router.patch("/vendors/{vendor_id}/remediations/{remediation_id}")
def update_remediation(
    vendor_id: uuid.UUID,
    remediation_id: uuid.UUID,
    body: RemediationUpdateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.update_remediation(
        get_ctx(request),
        p,
        vendor_id,
        remediation_id,
        status=body.status,
        mitigation_note=body.mitigation_note,
    )


@router.get("/vendors/{vendor_id}/contracts")
def vendor_contracts(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.list_vendor_contracts(get_ctx(request), p, vendor_id)


@router.get("/vendors/{vendor_id}/incidents")
def list_incidents(
    vendor_id: uuid.UUID, request: Request, p: Principal = Depends(get_principal)
) -> dict[str, Any]:
    return enterprise.list_incidents(get_ctx(request), p, vendor_id)


@router.post("/vendors/{vendor_id}/incidents", status_code=201)
def create_incident(
    vendor_id: uuid.UUID,
    body: IncidentCreateIn,
    request: Request,
    p: Principal = Depends(get_principal),
) -> dict[str, Any]:
    return enterprise.create_incident(
        get_ctx(request),
        p,
        vendor_id,
        title=body.title,
        severity=body.severity,
        sla_breach=body.sla_breach,
        summary=body.summary,
    )
