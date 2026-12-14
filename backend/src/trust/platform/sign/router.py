"""FastAPI router for Rooman Sign (`/api/v1/sign`)."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from trust.platform.identity.auth import get_ctx, get_principal
from trust.platform.sign import service as sign_svc

router = APIRouter(prefix="/api/v1/sign", tags=["rooman-sign"])


class SignerInput(BaseModel):
    name: str
    email: str
    role: str = "signer"
    routing_order: int = 1


class FieldInput(BaseModel):
    signer_email: str
    field_type: str = "signature"
    label: str = "Signature"
    page_no: int = 1
    x: float = 0.1
    y: float = 0.75
    width: float = 0.3
    height: float = 0.08
    required: bool = True


class CreateEnvelopeRequest(BaseModel):
    title: str
    source_module: str = "contracts"
    source_entity_id: uuid.UUID | None = None
    signing_order: str = "parallel"
    document_sha256: str | None = None
    expires_in_hours: int = Field(default=168, ge=1, le=8760)
    signers: list[SignerInput]
    fields: list[FieldInput] | None = None


class CancelEnvelopeRequest(BaseModel):
    reason: str = "cancelled"


class VerifyOtpRequest(BaseModel):
    otp_code: str


class SubmitSignatureRequest(BaseModel):
    signature_type: str
    signature_value: str
    consent_accepted: bool
    field_values: dict[str, str] | None = None


@router.post("/envelopes", status_code=201)
def create_envelope_endpoint(req: CreateEnvelopeRequest, request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    p = get_principal(request)
    return sign_svc.create_envelope(
        ctx,
        p,
        title=req.title,
        source_module=req.source_module,
        source_entity_id=req.source_entity_id,
        signing_order=req.signing_order,
        document_sha256=req.document_sha256,
        expires_in_hours=req.expires_in_hours,
        signers=[s.model_dump() for s in req.signers],
        fields=[f.model_dump() for f in req.fields] if req.fields else None,
    )


@router.get("/envelopes")
def list_envelopes_endpoint(request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    p = get_principal(request)
    return {"items": sign_svc.list_envelopes(ctx, p)}


@router.get("/envelopes/{envelope_id}")
def get_envelope_endpoint(envelope_id: uuid.UUID, request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    p = get_principal(request)
    return sign_svc.get_envelope(ctx, p, envelope_id)


@router.post("/envelopes/{envelope_id}/cancel")
def cancel_envelope_endpoint(
    envelope_id: uuid.UUID, req: CancelEnvelopeRequest, request: Request
) -> dict[str, Any]:
    ctx = get_ctx(request)
    p = get_principal(request)
    return sign_svc.cancel_envelope(ctx, p, envelope_id, reason=req.reason)


@router.get("/envelopes/{envelope_id}/verify")
def verify_envelope_endpoint(envelope_id: uuid.UUID, request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    p = get_principal(request)
    return sign_svc.verify_envelope(ctx, p, envelope_id)


@router.get("/envelopes/{envelope_id}/signed-pdf")
def download_signed_pdf_endpoint(envelope_id: uuid.UUID, request: Request) -> Response:
    ctx = get_ctx(request)
    p = get_principal(request)
    pdf_bytes = sign_svc.download_signed_pdf(ctx, p, envelope_id)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="signed-{envelope_id}.pdf"'},
    )


@router.get("/envelopes/{envelope_id}/evidence")
def download_evidence_endpoint(envelope_id: uuid.UUID, request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    p = get_principal(request)
    return sign_svc.download_evidence_report(ctx, p, envelope_id)


@router.get("/sessions/{token}")
def get_signer_session_endpoint(token: str, request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    return sign_svc.get_signer_session(ctx, token)


@router.post("/sessions/{token}/otp")
def send_signer_otp_endpoint(token: str, request: Request) -> dict[str, Any]:
    ctx = get_ctx(request)
    return sign_svc.send_signer_otp(ctx, token)


@router.post("/sessions/{token}/otp/verify")
def verify_signer_otp_endpoint(
    token: str, req: VerifyOtpRequest, request: Request
) -> dict[str, Any]:
    ctx = get_ctx(request)
    ip = request.client.host if request.client else None
    return sign_svc.verify_signer_otp(ctx, token, req.otp_code, ip_address=ip)


@router.post("/sessions/{token}/submit")
def submit_signature_endpoint(
    token: str, req: SubmitSignatureRequest, request: Request
) -> dict[str, Any]:
    ctx = get_ctx(request)
    ip = request.client.host if request.client else None
    ua = request.headers.get("user-agent")
    return sign_svc.submit_signature(
        ctx,
        token,
        signature_type=req.signature_type,
        signature_value=req.signature_value,
        consent_accepted=req.consent_accepted,
        field_values=req.field_values,
        ip_address=ip,
        user_agent=ua,
    )
