"""Rooman Sign service — reusable internal Simple Electronic Signature workflow engine."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import io
import json
import logging
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from pypdf import PdfReader, PdfWriter
from sqlalchemy import select
from sqlalchemy.orm import Session

from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.identity.mailer import Email
from trust.platform.sign.models import SignAuditEvent, SignEnvelope, SignField, SignSigner
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, Unauthenticated, ValidationFailed
from trust.shared.outbox import OutboxEvent
from trust.shared.storage import tenant_key

log = logging.getLogger("trust.sign")

SIMPLE_ESIGN_NOTICE = (
    "Simple Electronic Signature (Email/OTP + Drawn/Typed Consent). "
    "Not Aadhaar eSign or licensed Digital Signature Certificate (DSC)."
)
GENESIS_HASH = "0" * 64
_OTP_TTL_MINUTES = 10
_MAX_OTP_ATTEMPTS = 5


def _now() -> datetime:
    return datetime.now(UTC)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def compute_event_hash(
    *,
    prev_hash: str,
    seq_no: int,
    event_type: str,
    actor_email: str | None,
    payload: dict[str, Any],
) -> str:
    canonical = json.dumps(
        {
            "prev_hash": prev_hash,
            "seq_no": seq_no,
            "event_type": event_type,
            "actor_email": actor_email or "",
            "payload": payload,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return _sha256_text(canonical)


def verify_audit_chain(events: list[SignAuditEvent | dict[str, Any]]) -> dict[str, Any]:
    """Verify tamper-evident prev_hash -> event_hash chain over an ordered event sequence."""
    expected_prev = GENESIS_HASH
    for idx, ev in enumerate(events, start=1):
        if isinstance(ev, dict):
            seq_no = int(ev["seq_no"])
            event_type = str(ev["event_type"])
            actor_email = ev.get("actor_email")
            payload = dict(ev.get("payload") or {})
            prev_hash = str(ev["prev_hash"])
            event_hash = str(ev["event_hash"])
        else:
            seq_no = ev.seq_no
            event_type = ev.event_type
            actor_email = ev.actor_email
            payload = dict(ev.payload or {})
            prev_hash = ev.prev_hash
            event_hash = ev.event_hash

        if seq_no != idx:
            return {"valid": False, "broken_at_seq": seq_no, "reason": "sequence_gap"}
        if prev_hash != expected_prev:
            return {"valid": False, "broken_at_seq": seq_no, "reason": "prev_hash_mismatch"}
        recomputed = compute_event_hash(
            prev_hash=prev_hash,
            seq_no=seq_no,
            event_type=event_type,
            actor_email=actor_email,
            payload=payload,
        )
        if event_hash != recomputed:
            return {"valid": False, "broken_at_seq": seq_no, "reason": "event_hash_mismatch"}
        expected_prev = event_hash
    return {
        "valid": True,
        "event_count": len(events),
        "head_hash": expected_prev,
    }


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_certificate_pdf(lines: list[str], source_pdf_bytes: bytes | None = None) -> bytes:
    """Generate a valid PDF containing the Rooman Sign Certificate of Completion."""
    stream_lines = ["BT", "/F1 11 Tf", "50 760 Td", "15 TL"]
    for idx, line in enumerate(lines):
        safe = _pdf_escape(line[:110])
        if idx == 0:
            stream_lines.append(f"({safe}) Tj")
        else:
            stream_lines.append(f"T* ({safe}) Tj")
    stream_lines.append("ET")
    content_bytes = "\n".join(stream_lines).encode("latin-1", errors="replace")

    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
        ),
        (
            f"4 0 obj\n<< /Length {len(content_bytes)} >>\nstream\n".encode("ascii")
            + content_bytes
            + b"\nendstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(
        (
            f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
            f"startxref\n{xref_pos}\n%%EOF\n"
        ).encode("ascii")
    )
    cert_pdf = buf.getvalue()

    if source_pdf_bytes and source_pdf_bytes.startswith(b"%PDF"):
        try:
            writer = PdfWriter()
            for page in PdfReader(io.BytesIO(source_pdf_bytes)).pages:
                writer.add_page(page)
            for page in PdfReader(io.BytesIO(cert_pdf)).pages:
                writer.add_page(page)
            out = io.BytesIO()
            writer.write(out)
            return out.getvalue()
        except Exception:  # noqa: BLE001 - fall back to certificate PDF if source is non-PDF
            log.debug("could not merge source PDF into certificate; returning certificate only")
    return cert_pdf


def _append_audit_event(
    s: Session,
    *,
    tenant_id: uuid.UUID,
    envelope_id: uuid.UUID,
    event_type: str,
    actor_email: str | None = None,
    actor_ip: str | None = None,
    payload: dict[str, Any] | None = None,
) -> SignAuditEvent:
    last = s.execute(
        select(SignAuditEvent)
        .where(SignAuditEvent.envelope_id == envelope_id)
        .order_by(SignAuditEvent.seq_no.desc())
        .limit(1)
    ).scalar_one_or_none()
    seq_no = (last.seq_no + 1) if last else 1
    prev_hash = last.event_hash if last else GENESIS_HASH
    body = dict(payload or {})
    event_hash = compute_event_hash(
        prev_hash=prev_hash,
        seq_no=seq_no,
        event_type=event_type,
        actor_email=actor_email,
        payload=body,
    )
    ev = SignAuditEvent(
        tenant_id=tenant_id,
        envelope_id=envelope_id,
        seq_no=seq_no,
        event_type=event_type,
        actor_email=actor_email,
        actor_ip=actor_ip,
        payload=body,
        prev_hash=prev_hash,
        event_hash=event_hash,
    )
    s.add(ev)
    s.flush()
    return ev


def _tenant_from_token(raw_token: str) -> uuid.UUID:
    if "." not in raw_token:
        raise Unauthenticated("invalid signing session token")
    try:
        return uuid.UUID(raw_token.split(".", 1)[0])
    except ValueError as exc:
        raise Unauthenticated("invalid signing session token") from exc


def _send_signer_invite(
    ctx: PlatformContext,
    *,
    envelope: SignEnvelope,
    signer: SignSigner,
    raw_token: str,
) -> None:
    link = f"{ctx.settings.app_base_url.rstrip('/')}/sign/{raw_token}"
    try:
        ctx.mailer.send(
            Email(
                to=signer.email,
                subject=f"[Rooman Sign] Signature requested: {envelope.title}",
                body=(
                    f"Hello {signer.name},\n\n"
                    f"You have been requested to sign '{envelope.title}' via Rooman Sign.\n"
                    f"Open your signing link: {link}\n\n"
                    f"Assurance level: {SIMPLE_ESIGN_NOTICE}\n"
                ),
            )
        )
    except Exception:  # noqa: BLE001 - mailer failure must not corrupt envelope state
        log.warning("rooman sign invite mail failed signer_id=%s", signer.id)


def _envelope_dict(
    env: SignEnvelope,
    signers: list[SignSigner],
    fields: list[SignField],
) -> dict[str, Any]:
    return {
        "id": str(env.id),
        "tenant_id": str(env.tenant_id),
        "source_module": env.source_module,
        "source_entity_id": str(env.source_entity_id) if env.source_entity_id else None,
        "title": env.title,
        "signing_order": env.signing_order,
        "signature_assurance_level": env.signature_assurance_level,
        "assurance_notice": SIMPLE_ESIGN_NOTICE,
        "status": env.status,
        "document_sha256": env.document_sha256,
        "signed_document_sha256": env.signed_document_sha256,
        "expires_at": env.expires_at.isoformat() if env.expires_at else None,
        "completed_at": env.completed_at.isoformat() if env.completed_at else None,
        "cancelled_at": env.cancelled_at.isoformat() if env.cancelled_at else None,
        "created_at": env.created_at.isoformat() if env.created_at else None,
        "signers": [
            {
                "id": str(sg.id),
                "name": sg.name,
                "email": sg.email,
                "role": sg.role,
                "routing_order": sg.routing_order,
                "status": sg.status,
                "otp_verified_at": sg.otp_verified_at.isoformat() if sg.otp_verified_at else None,
                "consent_accepted_at": (
                    sg.consent_accepted_at.isoformat() if sg.consent_accepted_at else None
                ),
                "signature_type": sg.signature_type,
                "signed_at": sg.signed_at.isoformat() if sg.signed_at else None,
            }
            for sg in signers
        ],
        "fields": [
            {
                "id": str(f.id),
                "signer_id": str(f.signer_id),
                "field_type": f.field_type,
                "label": f.label,
                "page_no": f.page_no,
                "x": f.x,
                "y": f.y,
                "width": f.width,
                "height": f.height,
                "required": f.required,
                "value": f.value,
                "filled_at": f.filled_at.isoformat() if f.filled_at else None,
            }
            for f in fields
        ],
    }


def _require_internal_human(p: Principal) -> None:
    if p.kind != "human" or p.user_kind == "external" or p.vendor_id is not None:
        raise Forbidden("internal user account required for signing management")


def create_envelope(
    ctx: PlatformContext,
    p: Principal,
    *,
    title: str,
    signers: list[dict[str, Any]],
    source_module: str = "contracts",
    source_entity_id: uuid.UUID | None = None,
    signing_order: str = "parallel",
    document_bytes: bytes | None = None,
    document_sha256: str | None = None,
    fields: list[dict[str, Any]] | None = None,
    expires_in_hours: int = 168,
    session: Session | None = None,
) -> dict[str, Any]:
    _require_internal_human(p)
    authorize(p, "contract.send_for_signature")
    if signing_order not in ("parallel", "sequential"):
        raise ValidationFailed("signing_order must be parallel or sequential")
    if not signers:
        raise ValidationFailed("at least one signer is required")
    if not title.strip():
        raise ValidationFailed("title is required")

    doc_hash = document_sha256 or _sha256_bytes(document_bytes or title.encode("utf-8"))
    expires_at = _now() + timedelta(hours=max(1, expires_in_hours))

    ctx_mgr = (
        contextlib.nullcontext(session)
        if session is not None
        else tenant_session(p.tenant_id, ctx.engine, p.user_id)
    )
    with ctx_mgr as s:
        env = SignEnvelope(
            tenant_id=p.tenant_id,
            source_module=source_module,
            source_entity_id=source_entity_id,
            title=title.strip(),
            signing_order=signing_order,
            signature_assurance_level="simple_electronic_signature",
            status="pending",
            document_sha256=doc_hash,
            expires_at=expires_at,
            created_by=p.user_id,
        )
        s.add(env)
        s.flush()

        if document_bytes:
            src_key = tenant_key(p.tenant_id, f"sign-{env.id}-source.pdf")
            ctx.objects.put(ctx.objects.released, src_key, document_bytes)
            env.source_storage_key = src_key

        created_signers: list[SignSigner] = []
        raw_tokens: dict[str, str] = {}
        for idx, item in enumerate(signers, start=1):
            raw_token = f"{p.tenant_id}.{secrets.token_urlsafe(32)}"
            routing_order = int(item.get("routing_order") or idx)
            is_active = signing_order == "parallel" or routing_order == 1
            sg = SignSigner(
                tenant_id=p.tenant_id,
                envelope_id=env.id,
                name=str(item["name"]).strip(),
                email=str(item["email"]).strip().lower(),
                role=str(item.get("role") or "signer"),
                routing_order=routing_order,
                status="sent" if is_active else "pending",
                access_token_hash=_sha256_text(raw_token),
            )
            s.add(sg)
            s.flush()
            created_signers.append(sg)
            raw_tokens[sg.email] = raw_token

        created_fields: list[SignField] = []
        if fields:
            email_to_signer = {sg.email: sg for sg in created_signers}
            for fld in fields:
                target = email_to_signer.get(str(fld.get("signer_email", "")).strip().lower())
                if target is None:
                    target = created_signers[0]
                sf = SignField(
                    tenant_id=p.tenant_id,
                    envelope_id=env.id,
                    signer_id=target.id,
                    field_type=str(fld.get("field_type") or "signature"),
                    label=str(fld.get("label") or "Signature"),
                    page_no=int(fld.get("page_no") or 1),
                    x=float(fld.get("x") if fld.get("x") is not None else 0.1),
                    y=float(fld.get("y") if fld.get("y") is not None else 0.75),
                    width=float(fld.get("width") if fld.get("width") is not None else 0.3),
                    height=float(fld.get("height") if fld.get("height") is not None else 0.08),
                    required=bool(fld.get("required", True)),
                )
                s.add(sf)
                created_fields.append(sf)
        else:
            for idx, sg in enumerate(created_signers):
                sf = SignField(
                    tenant_id=p.tenant_id,
                    envelope_id=env.id,
                    signer_id=sg.id,
                    field_type="signature",
                    label=f"Signature ({sg.name})",
                    page_no=1,
                    x=0.1,
                    y=min(0.85, 0.55 + idx * 0.12),
                    width=0.35,
                    height=0.08,
                    required=True,
                )
                s.add(sf)
                created_fields.append(sf)

        _append_audit_event(
            s,
            tenant_id=p.tenant_id,
            envelope_id=env.id,
            event_type="envelope_created",
            payload={
                "source_module": source_module,
                "signing_order": signing_order,
                "document_sha256": doc_hash,
                "signer_count": len(created_signers),
            },
        )
        s.flush()

        for sg in created_signers:
            if sg.status == "sent":
                _send_signer_invite(ctx, envelope=env, signer=sg, raw_token=raw_tokens[sg.email])

        out = _envelope_dict(env, created_signers, created_fields)
        out["signer_tokens"] = raw_tokens
        return out


def list_envelopes(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    _require_internal_human(p)
    authorize(p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        envs = list(
            s.execute(
                select(SignEnvelope).order_by(SignEnvelope.created_at.desc()).limit(100)
            ).scalars()
        )
        return [
            {
                "id": str(e.id),
                "source_module": e.source_module,
                "source_entity_id": str(e.source_entity_id) if e.source_entity_id else None,
                "title": e.title,
                "signing_order": e.signing_order,
                "signature_assurance_level": e.signature_assurance_level,
                "status": e.status,
                "document_sha256": e.document_sha256,
                "completed_at": e.completed_at.isoformat() if e.completed_at else None,
                "created_at": e.created_at.isoformat() if e.created_at else None,
            }
            for e in envs
        ]


def get_envelope(ctx: PlatformContext, p: Principal, envelope_id: uuid.UUID) -> dict[str, Any]:
    _require_internal_human(p)
    authorize(p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        env = s.get(SignEnvelope, envelope_id)
        if env is None:
            raise NotFound("signing envelope not found")
        signers = list(
            s.execute(
                select(SignSigner)
                .where(SignSigner.envelope_id == env.id)
                .order_by(SignSigner.routing_order, SignSigner.created_at)
            ).scalars()
        )
        fields = list(
            s.execute(select(SignField).where(SignField.envelope_id == env.id)).scalars()
        )
        return _envelope_dict(env, signers, fields)


def cancel_envelope(
    ctx: PlatformContext, p: Principal, envelope_id: uuid.UUID, reason: str = "cancelled"
) -> dict[str, Any]:
    _require_internal_human(p)
    authorize(p, "contract.send_for_signature")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        env = s.get(SignEnvelope, envelope_id)
        if env is None:
            raise NotFound("signing envelope not found")
        if env.status == "completed":
            raise Conflict("completed envelopes cannot be cancelled")
        if env.status == "cancelled":
            raise Conflict("envelope is already cancelled")
        now = _now()
        env.status = "cancelled"
        env.cancelled_at = now
        env.updated_at = now
        _append_audit_event(
            s,
            tenant_id=p.tenant_id,
            envelope_id=env.id,
            event_type="envelope_cancelled",
            payload={"reason": reason[:200]},
        )
        signers = list(
            s.execute(select(SignSigner).where(SignSigner.envelope_id == env.id)).scalars()
        )
        fields = list(
            s.execute(select(SignField).where(SignField.envelope_id == env.id)).scalars()
        )
        return _envelope_dict(env, signers, fields)


def _resolve_signer_session(s: Session, raw_token: str) -> tuple[SignEnvelope, SignSigner]:
    tok_hash = _sha256_text(raw_token)
    signer = s.execute(
        select(SignSigner).where(SignSigner.access_token_hash == tok_hash)
    ).scalar_one_or_none()
    if signer is None:
        raise Unauthenticated("signing session is invalid or expired")
    env = s.get(SignEnvelope, signer.envelope_id)
    if env is None:
        raise NotFound("signing envelope not found")
    if env.status == "cancelled":
        raise Forbidden("this signing request has been cancelled")
    if env.expires_at and _now() > env.expires_at and env.status != "completed":
        env.status = "expired"
        env.updated_at = _now()
        signer.status = "expired"
        _append_audit_event(
            s,
            tenant_id=env.tenant_id,
            envelope_id=env.id,
            event_type="envelope_expired",
            actor_email=signer.email,
        )
        raise Forbidden("this signing request has expired")
    return env, signer


def _is_signers_turn(s: Session, env: SignEnvelope, signer: SignSigner) -> bool:
    if env.signing_order != "sequential":
        return True
    earlier_unsigned = s.execute(
        select(SignSigner)
        .where(
            SignSigner.envelope_id == env.id,
            SignSigner.routing_order < signer.routing_order,
            SignSigner.status != "signed",
        )
        .limit(1)
    ).scalar_one_or_none()
    return earlier_unsigned is None


def get_signer_session(ctx: PlatformContext, raw_token: str) -> dict[str, Any]:
    tenant_id = _tenant_from_token(raw_token)
    with tenant_session(tenant_id, ctx.engine, None) as s:
        env, signer = _resolve_signer_session(s, raw_token)
        fields = list(
            s.execute(
                select(SignField).where(
                    SignField.envelope_id == env.id,
                    SignField.signer_id == signer.id,
                )
            ).scalars()
        )
        return {
            "envelope_id": str(env.id),
            "title": env.title,
            "status": env.status,
            "signing_order": env.signing_order,
            "signature_assurance_level": env.signature_assurance_level,
            "assurance_notice": SIMPLE_ESIGN_NOTICE,
            "document_sha256": env.document_sha256,
            "expires_at": env.expires_at.isoformat() if env.expires_at else None,
            "is_turn": _is_signers_turn(s, env, signer),
            "signer": {
                "id": str(signer.id),
                "name": signer.name,
                "email": signer.email,
                "role": signer.role,
                "status": signer.status,
                "otp_verified": signer.otp_verified_at is not None,
                "signed_at": signer.signed_at.isoformat() if signer.signed_at else None,
            },
            "fields": [
                {
                    "id": str(f.id),
                    "field_type": f.field_type,
                    "label": f.label,
                    "page_no": f.page_no,
                    "x": f.x,
                    "y": f.y,
                    "width": f.width,
                    "height": f.height,
                    "required": f.required,
                    "value": f.value,
                }
                for f in fields
            ],
        }


def send_signer_otp(ctx: PlatformContext, raw_token: str) -> dict[str, Any]:
    tenant_id = _tenant_from_token(raw_token)
    with tenant_session(tenant_id, ctx.engine, None) as s:
        env, signer = _resolve_signer_session(s, raw_token)
        if signer.status == "signed":
            raise Conflict("signer has already completed signing")
        if signer.otp_attempts >= _MAX_OTP_ATTEMPTS:
            raise Forbidden("maximum OTP verification attempts exceeded")
        code = f"{secrets.randbelow(1_000_000):06d}"
        signer.otp_hash = _sha256_text(code)
        signer.otp_expires_at = _now() + timedelta(minutes=_OTP_TTL_MINUTES)
        signer.otp_attempts = 0
        _append_audit_event(
            s,
            tenant_id=env.tenant_id,
            envelope_id=env.id,
            event_type="otp_sent",
            actor_email=signer.email,
        )
        ctx.mailer.send(
            Email(
                to=signer.email,
                subject=f"[Rooman Sign] Verification code for {env.title}",
                body=(
                    f"Your Rooman Sign one-time verification code is: {code}\n"
                    f"This code expires in {_OTP_TTL_MINUTES} minutes.\n"
                ),
            )
        )
        return {"sent": True, "expires_in_minutes": _OTP_TTL_MINUTES}


def verify_signer_otp(
    ctx: PlatformContext,
    raw_token: str,
    otp_code: str,
    *,
    ip_address: str | None = None,
) -> dict[str, Any]:
    tenant_id = _tenant_from_token(raw_token)
    invalid_otp = False
    with tenant_session(tenant_id, ctx.engine, None) as s:
        env, signer = _resolve_signer_session(s, raw_token)
        if not signer.otp_hash or not signer.otp_expires_at:
            raise ValidationFailed("no OTP has been requested for this session")
        if _now() > signer.otp_expires_at:
            raise ValidationFailed("OTP has expired; request a new code")
        if signer.otp_attempts >= _MAX_OTP_ATTEMPTS:
            raise Forbidden("maximum OTP verification attempts exceeded")
        signer.otp_attempts += 1
        if not hmac.compare_digest(_sha256_text(otp_code.strip()), signer.otp_hash):
            _append_audit_event(
                s,
                tenant_id=env.tenant_id,
                envelope_id=env.id,
                event_type="otp_failed",
                actor_email=signer.email,
                actor_ip=ip_address,
            )
            invalid_otp = True
        else:
            now = _now()
            signer.otp_verified_at = now
            # Single-use OTP: invalidate hash immediately after successful verification.
            signer.otp_hash = None
            signer.otp_expires_at = None
            if signer.status in ("pending", "sent"):
                signer.status = "verified"
            _append_audit_event(
                s,
                tenant_id=env.tenant_id,
                envelope_id=env.id,
                event_type="otp_verified",
                actor_email=signer.email,
                actor_ip=ip_address,
            )
            verified_at = now.isoformat()
    if invalid_otp:
        raise ValidationFailed("invalid OTP code")
    return {"verified": True, "verified_at": verified_at}


def submit_signature(
    ctx: PlatformContext,
    raw_token: str,
    *,
    signature_type: str,
    signature_value: str,
    consent_accepted: bool,
    field_values: dict[str, str] | None = None,
    ip_address: str | None = None,
    user_agent: str | None = None,
) -> dict[str, Any]:
    if signature_type not in ("typed", "drawn"):
        raise ValidationFailed("signature_type must be 'typed' or 'drawn'")
    if not signature_value.strip():
        raise ValidationFailed("signature_value is required")
    if not consent_accepted:
        raise ValidationFailed("explicit electronic signature consent is required")

    tenant_id = _tenant_from_token(raw_token)
    with tenant_session(tenant_id, ctx.engine, None) as s:
        env, signer = _resolve_signer_session(s, raw_token)
        if signer.status == "signed":
            raise Conflict("signer has already signed this document")
        if not _is_signers_turn(s, env, signer):
            raise Conflict("awaiting earlier signer in sequential signing order")
        if signer.otp_verified_at is None:
            raise Forbidden("email OTP verification is required before signing")

        now = _now()
        signer.consent_accepted_at = now
        signer.signature_type = signature_type
        signer.signature_value = signature_value.strip()
        signer.signer_ip = ip_address
        signer.signer_user_agent = (user_agent or "")[:512] or None
        signer.signed_at = now
        signer.status = "signed"

        fields = list(
            s.execute(
                select(SignField).where(
                    SignField.envelope_id == env.id,
                    SignField.signer_id == signer.id,
                )
            ).scalars()
        )
        vals = field_values or {}
        for f in fields:
            if str(f.id) in vals:
                f.value = vals[str(f.id)]
            elif f.field_type == "signature":
                f.value = f"[{signature_type}] {signer.name}"
            elif f.field_type == "date":
                f.value = now.date().isoformat()
            f.filled_at = now

        _append_audit_event(
            s,
            tenant_id=env.tenant_id,
            envelope_id=env.id,
            event_type="signer_signed",
            actor_email=signer.email,
            actor_ip=ip_address,
            payload={
                "signature_type": signature_type,
                "consent_accepted": True,
                "signature_sha256": _sha256_text(signer.signature_value),
            },
        )

        all_signers = list(
            s.execute(
                select(SignSigner)
                .where(SignSigner.envelope_id == env.id)
                .order_by(SignSigner.routing_order, SignSigner.created_at)
            ).scalars()
        )
        remaining = [sg for sg in all_signers if sg.status != "signed"]
        if remaining:
            env.status = "in_progress"
            env.updated_at = now
            if env.signing_order == "sequential":
                next_signer = remaining[0]
                if next_signer.status == "pending":
                    next_signer.status = "sent"
        else:
            _finalize_envelope(ctx, s, env, all_signers)

        s.flush()
        result = {
            "envelope_id": str(env.id),
            "envelope_status": env.status,
            "signed_at": now.isoformat(),
            "signed_document_sha256": env.signed_document_sha256,
            "assurance_notice": SIMPLE_ESIGN_NOTICE,
        }
        completed = env.status == "completed"

    if completed:
        try:
            ctx.dispatch_outbox(tenant_id)
        except Exception:  # noqa: BLE001 - outbox row remains queued for retry
            log.warning("rooman sign outbox dispatch deferred envelope_id=%s", result["envelope_id"])
    return result


def _finalize_envelope(
    ctx: PlatformContext,
    s: Session,
    env: SignEnvelope,
    signers: list[SignSigner],
) -> None:
    now = _now()
    source_bytes: bytes | None = None
    if env.source_storage_key:
        try:
            source_bytes = ctx.objects.get(ctx.objects.released, env.source_storage_key)
        except Exception:  # noqa: BLE001
            source_bytes = None

    cert_lines = [
        "ROOMAN SIGN - CERTIFICATE OF COMPLETION",
        f"Title: {env.title}",
        f"Envelope ID: {env.id}",
        f"Assurance Level: {SIMPLE_ESIGN_NOTICE}",
        f"Source Document SHA-256: {env.document_sha256}",
        f"Completed At (UTC): {now.isoformat()}",
        "Signers:",
    ]
    for sg in signers:
        cert_lines.append(
            f" - {sg.name} <{sg.email}> | {sg.signature_type} | "
            f"OTP Verified: {sg.otp_verified_at.isoformat() if sg.otp_verified_at else 'no'} | "
            f"Signed: {sg.signed_at.isoformat() if sg.signed_at else 'no'}"
        )

    signed_pdf = build_certificate_pdf(cert_lines, source_pdf_bytes=source_bytes)
    signed_hash = _sha256_bytes(signed_pdf)
    signed_key = tenant_key(env.tenant_id, f"sign-{env.id}-signed.pdf")
    ctx.objects.put(ctx.objects.released, signed_key, signed_pdf)

    env.signed_storage_key = signed_key
    env.signed_document_sha256 = signed_hash
    env.status = "completed"
    env.completed_at = now
    env.updated_at = now

    _append_audit_event(
        s,
        tenant_id=env.tenant_id,
        envelope_id=env.id,
        event_type="envelope_completed",
        payload={
            "signed_document_sha256": signed_hash,
            "assurance_level": env.signature_assurance_level,
        },
    )

    events = list(
        s.execute(
            select(SignAuditEvent)
            .where(SignAuditEvent.envelope_id == env.id)
            .order_by(SignAuditEvent.seq_no)
        ).scalars()
    )
    evidence = {
        "envelope_id": str(env.id),
        "title": env.title,
        "source_module": env.source_module,
        "source_entity_id": str(env.source_entity_id) if env.source_entity_id else None,
        "signature_assurance_level": env.signature_assurance_level,
        "assurance_notice": SIMPLE_ESIGN_NOTICE,
        "document_sha256": env.document_sha256,
        "signed_document_sha256": signed_hash,
        "completed_at": now.isoformat(),
        "audit_chain": verify_audit_chain(events),
        "signers": [
            {
                "name": sg.name,
                "email": sg.email,
                "role": sg.role,
                "routing_order": sg.routing_order,
                "otp_verified_at": sg.otp_verified_at.isoformat() if sg.otp_verified_at else None,
                "consent_accepted_at": (
                    sg.consent_accepted_at.isoformat() if sg.consent_accepted_at else None
                ),
                "signature_type": sg.signature_type,
                "signer_ip": sg.signer_ip,
                "signed_at": sg.signed_at.isoformat() if sg.signed_at else None,
            }
            for sg in signers
        ],
    }
    ev_key = tenant_key(env.tenant_id, f"sign-{env.id}-evidence.json")
    ctx.objects.put(
        ctx.objects.released,
        ev_key,
        json.dumps(evidence, indent=2).encode("utf-8"),
    )
    env.evidence_storage_key = ev_key
    s.add(
        OutboxEvent(
            tenant_id=env.tenant_id,
            type="sign.envelope.completed",
            schema_version=1,
            payload={
                "envelope_id": str(env.id),
                "source_module": env.source_module,
                "source_entity_id": str(env.source_entity_id) if env.source_entity_id else None,
                "signed_storage_key": env.signed_storage_key,
                "signed_document_sha256": signed_hash,
                "completed_at": now.isoformat(),
                "signers": [
                    {
                        "name": sg.name,
                        "email": sg.email,
                        "role": sg.role,
                        "status": sg.status,
                        "signed_at": sg.signed_at.isoformat() if sg.signed_at else None,
                    }
                    for sg in signers
                ],
            },
            correlation_id=f"sign-{env.id}",
        )
    )


def verify_envelope(ctx: PlatformContext, p: Principal, envelope_id: uuid.UUID) -> dict[str, Any]:
    _require_internal_human(p)
    authorize(p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        env = s.get(SignEnvelope, envelope_id)
        if env is None:
            raise NotFound("signing envelope not found")
        events = list(
            s.execute(
                select(SignAuditEvent)
                .where(SignAuditEvent.envelope_id == env.id)
                .order_by(SignAuditEvent.seq_no)
            ).scalars()
        )
        chain_check = verify_audit_chain(events)
        signed_pdf_match: bool | None = None
        if env.signed_storage_key and env.signed_document_sha256:
            try:
                raw_pdf = ctx.objects.get(ctx.objects.released, env.signed_storage_key)
                signed_pdf_match = _sha256_bytes(raw_pdf) == env.signed_document_sha256
            except Exception:  # noqa: BLE001
                signed_pdf_match = False
        return {
            "envelope_id": str(env.id),
            "status": env.status,
            "signature_assurance_level": env.signature_assurance_level,
            "assurance_notice": SIMPLE_ESIGN_NOTICE,
            "document_sha256": env.document_sha256,
            "signed_document_sha256": env.signed_document_sha256,
            "signed_pdf_integrity_ok": signed_pdf_match,
            "audit_chain": chain_check,
            "verified": bool(chain_check.get("valid")) and (signed_pdf_match is not False),
        }


def download_signed_pdf(ctx: PlatformContext, p: Principal, envelope_id: uuid.UUID) -> bytes:
    _require_internal_human(p)
    authorize(p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        env = s.get(SignEnvelope, envelope_id)
        if env is None or not env.signed_storage_key:
            raise NotFound("signed PDF is not available")
        return ctx.objects.get(ctx.objects.released, env.signed_storage_key)


def download_evidence_report(
    ctx: PlatformContext, p: Principal, envelope_id: uuid.UUID
) -> dict[str, Any]:
    _require_internal_human(p)
    authorize(p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        env = s.get(SignEnvelope, envelope_id)
        if env is None or not env.evidence_storage_key:
            raise NotFound("evidence report is not available")
        raw = ctx.objects.get(ctx.objects.released, env.evidence_storage_key)
        return dict(json.loads(raw.decode("utf-8")))
