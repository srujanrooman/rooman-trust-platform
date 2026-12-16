"""Vendor onboarding use-cases.

Authorization layering (all server-side): tenant isolation by RLS; permission via `authorize`;
and, inside a tenant, resource scope — an external vendor user can only reach their own vendor
(other vendors answer 404, indistinguishable from "does not exist").
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trust.modules.vendors import analysis, risk
from trust.modules.vendors.catalogue import (
    ACTION_PERMISSION,
    DOC_TYPES,
    REASON_REQUIRED,
    REQUIREMENTS,
    TRANSITIONS,
    VENDOR_EDITABLE_BY_VENDOR,
)
from trust.modules.vendors.files import (
    SignatureScanner,
    extract_text,
    safe_filename,
    validate_upload,
)
from trust.modules.vendors.models import (
    AiSuggestion,
    ChecklistItem,
    RiskAssessment,
    Vendor,
    VendorContact,
    VendorDocument,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.models import MembershipRole, RolePermission
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.platform.identity.mailer import Email
from trust.platform.tenancy import service as tenancy
from trust.platform.tenancy.models import Membership, Tenant
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, DomainError, Forbidden, NotFound, ValidationFailed
from trust.shared.files import scanner_for
from trust.shared.outbox import OutboxEvent
from trust.shared.storage import tenant_key

SCANNER = SignatureScanner()
ANALYZER: analysis.DocumentAnalyzer = analysis.RuleBasedAnalyzer()


class InvalidTransition(DomainError):
    status = 409
    code = "INVALID_TRANSITION"
    title = "Invalid state transition"


def _now() -> datetime:
    return datetime.now(UTC)


def _is_external(p: Principal) -> bool:
    return p.user_kind == "external"


def _check(ctx: PlatformContext, p: Principal, permission: str) -> None:
    """authorize + audit the denial (same behaviour as the require_permission dependency)."""
    try:
        authorize(p, permission)
    except Forbidden:
        with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
            record_tenant_event(
                s,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                action="authz.denied",
                resource_kind="vendor",
                resource_id=None,
                outcome="denied",
                correlation_id=p.correlation_id,
                metadata={"permission": permission},
            )
        raise


def _audit(
    s: Session,
    p: Principal,
    action: str,
    kind: str,
    rid: uuid.UUID | None,
    meta: dict[str, Any] | None = None,
) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        action=action,
        resource_kind=kind,
        resource_id=rid,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=meta,
    )


def _event(s: Session, p: Principal, type_: str, vendor: Vendor) -> None:
    # Ids and state only; no personal data in events (Step 11 event catalogue rule).
    s.add(
        OutboxEvent(
            tenant_id=p.tenant_id,
            type=type_,
            payload={"vendor_id": str(vendor.id), "status": vendor.status},
            correlation_id=p.correlation_id,
        )
    )


def _scope(s: Session, p: Principal, vendor_id: uuid.UUID) -> Vendor:
    v = s.get(Vendor, vendor_id)  # RLS already limits to the caller's tenant
    if v is None or (_is_external(p) and p.vendor_id != vendor_id):
        raise NotFound("vendor not found")
    return v


def _tax_hash(ctx: PlatformContext, tax_id: str) -> tuple[str, str]:
    norm = "".join(ch for ch in tax_id.upper() if ch.isalnum())
    if len(norm) < 6:
        raise ValidationFailed("tax identifier looks too short")
    digest = hmac.new(
        ctx.settings.hash_pepper.get_secret_value().encode(), norm.encode(), hashlib.sha256
    ).hexdigest()
    return digest, norm[-4:]


def _primary_contact(s: Session, vendor_id: uuid.UUID) -> VendorContact | None:
    return (
        s.execute(
            select(VendorContact)
            .where(VendorContact.vendor_id == vendor_id)
            .order_by(VendorContact.is_primary.desc())
        )
        .scalars()
        .first()
    )


def _items(s: Session, vendor_id: uuid.UUID) -> list[ChecklistItem]:
    return list(
        s.execute(
            select(ChecklistItem)
            .where(ChecklistItem.vendor_id == vendor_id)
            .order_by(ChecklistItem.mandatory.desc(), ChecklistItem.requirement_key)
        ).scalars()
    )


def _vendor_view(s: Session, p: Principal, v: Vendor) -> dict[str, Any]:
    c = _primary_contact(s, v.id)
    out: dict[str, Any] = {
        "id": str(v.id),
        "legal_name": v.legal_name,
        "display_name": v.display_name,
        "category": v.category,
        "country": v.country,
        "status": v.status,
        "status_reason": v.status_reason,
        "tax_id_last4": v.tax_id_last4,
        "contact": {"name": c.name, "email": c.email, "phone": c.phone} if c else None,
        "submitted_at": v.submitted_at.isoformat() if v.submitted_at else None,
        "created_at": v.created_at.isoformat(),
    }
    if not _is_external(p):  # internal-only judgement fields
        out["risk_tier"] = v.risk_tier
        out["decided_at"] = v.decided_at.isoformat() if v.decided_at else None
    return out


def _item_view(i: ChecklistItem) -> dict[str, Any]:
    return {
        "requirement_key": i.requirement_key,
        "label": REQUIREMENTS[i.requirement_key][0],
        "mandatory": i.mandatory,
        "status": i.status,
        "document_id": str(i.document_id) if i.document_id else None,
        "expires_on": i.expires_on.isoformat() if i.expires_on else None,
        "note": i.note,
    }


def _doc_view(d: VendorDocument) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "doc_type": d.doc_type,
        "filename": d.filename,
        "content_type": d.content_type,
        "size_bytes": d.size_bytes,
        "sha256": d.sha256,
        "status": d.status,
        "scan_result": d.scan_result,
        "analysis_status": d.analysis_status,
        "created_at": d.created_at.isoformat(),
    }


def _mail(ctx: PlatformContext, mails: list[Email]) -> None:
    for m in mails:
        ctx.mailer.send(m)


def _reviewer_emails(s: Session) -> list[str]:
    from trust.platform.identity.models import AppUser

    rows = s.execute(
        select(AppUser.email)
        .join(Membership, Membership.user_id == AppUser.id)
        .join(MembershipRole, MembershipRole.membership_id == Membership.id)
        .join(RolePermission, RolePermission.role_id == MembershipRole.role_id)
        .where(Membership.status == "active", RolePermission.permission_key == "vendor.verify")
        .distinct()
    ).scalars()
    return list(rows)


# ---------------------------------------------------------------- vendors


@dataclass(frozen=True)
class VendorInput:
    legal_name: str
    display_name: str | None
    category: str | None
    country: str | None
    contact_name: str
    contact_email: str
    contact_phone: str | None


def create_vendor(ctx: PlatformContext, p: Principal, data: VendorInput) -> dict[str, Any]:
    _check(ctx, p, "vendor.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = Vendor(
            tenant_id=p.tenant_id,
            legal_name=data.legal_name.strip(),
            display_name=data.display_name,
            category=data.category,
            country=data.country.upper() if data.country else None,
            created_by=p.user_id,
        )
        s.add(v)
        s.flush()
        s.add(
            VendorContact(
                tenant_id=p.tenant_id,
                vendor_id=v.id,
                name=data.contact_name,
                email=data.contact_email.strip().lower(),
                phone=data.contact_phone,
            )
        )
        for key, (_, mandatory) in REQUIREMENTS.items():
            s.add(
                ChecklistItem(
                    tenant_id=p.tenant_id, vendor_id=v.id, requirement_key=key, mandatory=mandatory
                )
            )
        s.flush()
        _audit(s, p, "vendor.created", "vendor", v.id)
        _event(s, p, "vendor.created", v)
        view = _vendor_view(s, p, v)
    ctx.dispatch_outbox(p.tenant_id)
    return view


def update_vendor(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    fields: dict[str, Any],
    tax_id: str | None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.profile.update" if _is_external(p) else "vendor.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        if v.status == "archived":
            raise InvalidTransition("archived vendors cannot be edited")
        if _is_external(p):
            if v.status not in VENDOR_EDITABLE_BY_VENDOR:
                raise InvalidTransition("profile cannot be edited in the current state")
            _auto_start(s, p, v)
        for k in ("legal_name", "display_name", "category", "country"):
            if k in fields and fields[k] is not None:
                val = fields[k].strip()
                setattr(v, k, val.upper() if k == "country" else val)
        if tax_id:
            v.tax_id_hash, v.tax_id_last4 = _tax_hash(ctx, tax_id)
            dup = s.execute(
                select(func.count())
                .select_from(Vendor)
                .where(Vendor.tax_id_hash == v.tax_id_hash, Vendor.id != v.id)
            ).scalar_one()
        else:
            dup = 0
        v.updated_at = _now()
        _audit(s, p, "vendor.updated", "vendor", v.id, {"fields": sorted(fields)})
        view = _vendor_view(s, p, v)
        if dup and not _is_external(p):  # duplicate detection is warn-only and internal-only
            view["warnings"] = ["another vendor in this organization has the same tax identifier"]
        return view


def _auto_start(s: Session, p: Principal, v: Vendor) -> None:
    if v.status == "invited" and _is_external(p):
        v.status = "onboarding"
        _audit(s, p, "vendor.onboarding.started", "vendor", v.id)


def list_vendors(ctx: PlatformContext, p: Principal, status: str | None) -> list[dict[str, Any]]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        q = select(Vendor).order_by(Vendor.created_at.desc())
        if _is_external(p):
            q = q.where(Vendor.id == p.vendor_id)
        if status:
            q = q.where(Vendor.status == status)
        return [_vendor_view(s, p, v) for v in s.execute(q).scalars()]


def get_vendor(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        out = _vendor_view(s, p, v)
        out["checklist"] = [_item_view(i) for i in _items(s, vendor_id)]
        return out


def invite_vendor(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> dict[str, Any]:
    _check(ctx, p, "vendor.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        if v.status not in ("draft", "invited"):
            raise InvalidTransition("only draft or invited vendors can be (re)invited")
        c = _primary_contact(s, vendor_id)
        if c is None:
            raise ValidationFailed("a primary contact email is required")
        email = c.email
    tenancy.create_invitation(ctx, p, email, ["external_vendor"], vendor_id=vendor_id)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        v.status = "invited"
        _audit(s, p, "vendor.invited", "vendor", v.id)
        _event(s, p, "vendor.invited", v)
        view = _vendor_view(s, p, v)
    ctx.dispatch_outbox(p.tenant_id)
    return view


# ------------------------------------------------------------- documents


def _editable_for(p: Principal, v: Vendor) -> None:
    if v.status == "archived":
        raise InvalidTransition("archived vendors cannot receive documents")
    if _is_external(p) and v.status not in VENDOR_EDITABLE_BY_VENDOR:
        raise InvalidTransition("documents cannot be added in the current state")


def upload_document(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    doc_type: str,
    filename: str | None,
    data: bytes,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.document.upload")
    if doc_type not in DOC_TYPES:
        raise ValidationFailed(f"doc_type must be one of: {', '.join(sorted(DOC_TYPES))}")
    content_type = validate_upload(data, ctx.settings.max_upload_bytes)
    name = safe_filename(filename)
    sha = hashlib.sha256(data).hexdigest()
    store = ctx.objects

    # 1) record + quarantine (one transaction: no orphan object without a row)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        _editable_for(p, v)
        _auto_start(s, p, v)
        doc = VendorDocument(
            tenant_id=p.tenant_id,
            vendor_id=vendor_id,
            doc_type=doc_type,
            filename=name,
            content_type=content_type,
            size_bytes=len(data),
            sha256=sha,
            uploaded_by=p.user_id,
        )
        s.add(doc)
        s.flush()
        doc_id = doc.id
        key = tenant_key(p.tenant_id, str(doc_id))
        store.put(store.quarantine, key, data)
        _audit(s, p, "document.uploaded", "vendor_document", doc_id, {"doc_type": doc_type})
        vendor_name = v.legal_name

    # 2) scan, then release or reject
    verdict = (scanner_for(ctx.settings) if ctx.settings.env == "production" else SCANNER).scan(
        data, content_type
    )
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        doc2 = s.get(VendorDocument, doc_id)
        assert doc2 is not None
        doc2.scan_result = verdict.detail
        if not verdict.clean:
            doc2.status = "rejected"
            doc2.analysis_status = "failed"
            store.delete(store.quarantine, key)
            _audit(s, p, "document.rejected", "vendor_document", doc_id, {"reason": verdict.detail})
            s.add(
                OutboxEvent(
                    tenant_id=p.tenant_id,
                    type="document.invalidated",
                    payload={
                        "source_module": "vendors",
                        "source_document_id": str(doc_id),
                        "source_sha256": doc2.sha256,
                        "reason": "rejected",
                    },
                    correlation_id=p.correlation_id,
                )
            )
            return _doc_view(doc2)
        store.put(store.released, key, data)
        store.delete(store.quarantine, key)
        doc2.status = "released"
        _audit(s, p, "document.released", "vendor_document", doc_id)
        if doc_type in REQUIREMENTS:
            item = s.execute(
                select(ChecklistItem).where(
                    ChecklistItem.vendor_id == vendor_id,
                    ChecklistItem.requirement_key == doc_type,
                )
            ).scalar_one()
            old_doc_id = item.document_id
            # A new upload invalidates any earlier verification of this requirement.
            item.status = "submitted"
            item.document_id = doc_id
            item.verified_by = None
            item.verified_at = None
            item.expires_on = None
            if old_doc_id is not None and old_doc_id != doc_id:
                s.add(
                    OutboxEvent(
                        tenant_id=p.tenant_id,
                        type="document.invalidated",
                        payload={
                            "source_module": "vendors",
                            "source_document_id": str(old_doc_id),
                            "reason": "replaced",
                        },
                        correlation_id=p.correlation_id,
                    )
                )

    # 3) analysis (suggestions only; never changes vendor state)
    text = extract_text(data, content_type)
    try:
        raw = ANALYZER.analyze(text, doc_type, vendor_name)
        status = "manual_required" if text is None else "done"
    except Exception:  # noqa: BLE001 - analysis failure must not lose the upload
        raw, status = [], "failed"
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        doc3 = s.get(VendorDocument, doc_id)
        assert doc3 is not None
        doc3.analysis_status = status
        for r in raw:
            s.add(
                AiSuggestion(
                    tenant_id=p.tenant_id,
                    vendor_id=vendor_id,
                    document_id=doc_id,
                    kind=r.kind,
                    value=r.value,
                    severity=r.severity,
                    confidence=r.confidence,
                    evidence=r.evidence,
                    method=analysis.METHOD,
                )
            )
        _audit(
            s,
            p,
            "document.analyzed",
            "vendor_document",
            doc_id,
            {"method": analysis.METHOD, "suggestions": len(raw), "status": status},
        )
        return _doc_view(doc3)


def list_documents(
    ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID
) -> list[dict[str, Any]]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        rows = s.execute(
            select(VendorDocument)
            .where(VendorDocument.vendor_id == vendor_id)
            .order_by(VendorDocument.created_at.desc())
        ).scalars()
        return [_doc_view(d) for d in rows]


def download_document(
    ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID, doc_id: uuid.UUID
) -> tuple[bytes, str, str]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        d = s.get(VendorDocument, doc_id)
        if d is None or d.vendor_id != vendor_id or d.status != "released":
            raise NotFound("document not found")
        _audit(s, p, "document.downloaded", "vendor_document", d.id)
        name, ctype = d.filename, d.content_type
    data = ctx.objects.get(ctx.objects.released, tenant_key(p.tenant_id, str(doc_id)))
    return data, name, ctype


# -------------------------------------------------------------- checklist


def verify_checklist(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    key: str,
    status: str,
    note: str | None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.verify")
    if status not in ("verified", "rejected", "waived"):
        raise ValidationFailed("status must be verified, rejected or waived")
    if status in ("rejected", "waived") and not (note and note.strip()):
        raise ValidationFailed("a note is required to reject or waive an item")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        if v.status not in ("submitted", "in_review"):
            raise InvalidTransition("checklist can be verified once the vendor has submitted")
        item = s.execute(
            select(ChecklistItem).where(
                ChecklistItem.vendor_id == vendor_id, ChecklistItem.requirement_key == key
            )
        ).scalar_one_or_none()
        if item is None:
            raise NotFound("checklist item not found")
        if status == "verified":
            if item.status != "submitted" or item.document_id is None:
                raise InvalidTransition("only items with a released document can be verified")
            v.last_verified_by = p.user_id
        item.status = status
        item.note = note
        item.verified_by = p.user_id
        item.verified_at = _now()
        _audit(s, p, f"checklist.{status}", "checklist_item", item.id, {"requirement": key})
        return _item_view(item)


# ------------------------------------------------------------ transitions


def transition(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    action: str,
    reason: str | None,
    risk_tier: str | None,
) -> dict[str, Any]:
    if action not in TRANSITIONS:
        raise NotFound("unknown action")
    _check(ctx, p, ACTION_PERMISSION[action])
    if action == "submit" and not _is_external(p):
        # External submit is reserved for vendor accounts; internal staff use submit-internal.
        raise Forbidden("this action is not available to your account type")
    if action != "submit" and _is_external(p):
        raise Forbidden("this action is not available to your account type")
    if action in REASON_REQUIRED and not (reason and reason.strip()):
        raise ValidationFailed("a reason is required for this action")
    mails: list[Email] = []
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        allowed_from, to_state = TRANSITIONS[action]
        if v.status not in allowed_from:
            raise InvalidTransition(f"cannot {action} a vendor in state {v.status}")
        items = _items(s, vendor_id)
        contact = _primary_contact(s, vendor_id)

        if action in ("submit", "submit-internal"):
            missing = [
                k
                for k, ok in (
                    ("legal_name", bool(v.legal_name)),
                    ("country", bool(v.country)),
                    ("tax_id", bool(v.tax_id_hash)),
                    ("contact", contact is not None),
                )
                if not ok
            ]
            missing += [
                f"document:{i.requirement_key}"
                for i in items
                if i.mandatory and i.status not in ("submitted", "verified", "waived")
            ]
            if missing:
                raise ValidationFailed("onboarding is incomplete", missing=missing)
            v.submitted_at = _now()
            mails += [
                Email(
                    e,
                    f"Vendor submitted for review: {v.legal_name}",
                    "Open Rooman Trust to review.",
                )
                for e in _reviewer_emails(s)
            ]
        if action == "approve":
            unresolved = [
                i.requirement_key
                for i in items
                if i.mandatory and i.status not in ("verified", "waived")
            ]
            if unresolved:
                raise ValidationFailed(
                    "mandatory checklist items are not verified", missing=unresolved
                )
            if risk_tier not in ("low", "medium", "high"):
                raise ValidationFailed("risk_tier (low, medium or high) is required to approve")
            tenant = s.get(Tenant, p.tenant_id)
            if tenant is not None and tenant.vendor_four_eyes and v.last_verified_by == p.user_id:
                raise Conflict(
                    "four-eyes policy: the approver must differ from the last verifier",
                    code="FOUR_EYES_REQUIRED",
                )
            v.risk_tier = risk_tier
            v.decided_by, v.decided_at = p.user_id, _now()
        if action in ("reject", "request-changes", "approve", "suspend", "reinstate") and contact:
            subject = {
                "reject": "Your onboarding was not approved",
                "request-changes": "Changes requested for your onboarding",
                "approve": "Your onboarding is approved",
                "suspend": "Your vendor account was suspended",
                "reinstate": "Your vendor account was reinstated",
            }[action]
            body = (reason or "See Rooman Trust for details.") + "\n"
            mails.append(Email(contact.email, subject, body))
        previous = v.status
        v.status = to_state
        v.status_reason = reason if action in REASON_REQUIRED else None
        v.updated_at = _now()
        _audit(
            s,
            p,
            f"vendor.{action.replace('-', '_')}",
            "vendor",
            v.id,
            {"from": previous, "to": to_state, "has_reason": bool(reason)},
        )
        _event(s, p, f"vendor.onboarding.{to_state}", v)
        view = _vendor_view(s, p, v)
    _mail(ctx, mails)
    ctx.dispatch_outbox(p.tenant_id)
    return view


# ------------------------------------------------------------ AI + risk


def _suggestion_view(a: AiSuggestion) -> dict[str, Any]:
    return {
        "id": str(a.id),
        "document_id": str(a.document_id),
        "kind": a.kind,
        "value": a.value,
        "severity": a.severity,
        "confidence": a.confidence,
        "evidence": a.evidence,
        "method": a.method,
        "status": a.status,
    }


def list_suggestions(
    ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID, status: str | None
) -> list[dict[str, Any]]:
    _check(ctx, p, "ai.job.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        q = select(AiSuggestion).where(AiSuggestion.vendor_id == vendor_id)
        if status:
            q = q.where(AiSuggestion.status == status)
        return [
            _suggestion_view(a) for a in s.execute(q.order_by(AiSuggestion.created_at)).scalars()
        ]


def review_suggestion(
    ctx: PlatformContext, p: Principal, suggestion_id: uuid.UUID, decision: str
) -> dict[str, Any]:
    _check(ctx, p, "ai.result.review")
    if decision not in ("accept", "reject"):
        raise ValidationFailed("decision must be accept or reject")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        a = s.get(AiSuggestion, suggestion_id)
        if a is None:
            raise NotFound("suggestion not found")
        if a.status != "pending":
            raise Conflict("suggestion was already reviewed")
        v = _scope(s, p, a.vendor_id)
        applied: str | None = None
        if decision == "accept":
            if a.kind == "tax_id" and a.value:
                v.tax_id_hash, v.tax_id_last4 = _tax_hash(ctx, a.value)
                applied = "vendor.tax_id"
            elif a.kind == "expiry_date" and a.value:
                doc = s.get(VendorDocument, a.document_id)
                item = s.execute(
                    select(ChecklistItem).where(
                        ChecklistItem.vendor_id == v.id,
                        ChecklistItem.document_id == a.document_id,
                    )
                ).scalar_one_or_none()
                if doc is not None and item is not None:
                    item.expires_on = date.fromisoformat(a.value)
                    applied = "checklist.expires_on"
        a.status = "accepted" if decision == "accept" else "rejected"
        a.reviewed_by, a.reviewed_at = p.user_id, _now()
        _audit(
            s,
            p,
            f"ai.suggestion.{a.status}",
            "ai_suggestion",
            a.id,
            {"kind": a.kind, "applied": applied, "method": a.method},
        )
        return _suggestion_view(a)


def _risk_inputs(ctx: PlatformContext, s: Session, v: Vendor) -> risk.RiskInputs:
    items = _items(s, v.id)
    missing, expired, soon = risk.gaps_for(
        [(i.requirement_key, i.mandatory, i.status, i.expires_on) for i in items], date.today()
    )
    rejected = s.execute(
        select(func.count())
        .select_from(VendorDocument)
        .where(VendorDocument.vendor_id == v.id, VendorDocument.status == "rejected")
    ).scalar_one()
    warns = s.execute(
        select(func.count())
        .select_from(AiSuggestion)
        .where(
            AiSuggestion.vendor_id == v.id,
            AiSuggestion.severity == "warn",
            AiSuggestion.status != "rejected",
        )
    ).scalar_one()
    profile_missing = [k for k in ("country", "category") if not getattr(v, k)]
    return risk.RiskInputs(
        missing, expired, soon, int(rejected), int(warns), bool(v.tax_id_hash), profile_missing
    )


def assess_risk(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> dict[str, Any]:
    _check(ctx, p, "vendor.verify")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        score, tier, factors = risk.assess(_risk_inputs(ctx, s, v))
        row = RiskAssessment(
            tenant_id=p.tenant_id,
            vendor_id=vendor_id,
            score=score,
            tier=tier,
            factors=factors,
            method=risk.METHOD,
            created_by=p.user_id,
        )
        s.add(row)
        _audit(s, p, "vendor.risk_assessed", "vendor", v.id, {"score": score, "tier": tier})
        return {
            "score": score,
            "tier": tier,
            "factors": factors,
            "method": risk.METHOD,
            "advisory": True,
        }


def gaps(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        r = _risk_inputs(ctx, s, v)
        profile = [k for k in ("legal_name", "country") if not getattr(v, k)]
        if not v.tax_id_hash:
            profile.append("tax_id")
        return {
            "missing_documents": r.missing_mandatory,
            "expired_documents": r.expired,
            "expiring_soon": r.expiring_soon,
            "missing_profile_fields": profile,
        }


def dashboard(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    if _is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.execute(select(Vendor.status, func.count()).group_by(Vendor.status)).all()
        counts = {r[0]: int(r[1]) for r in rows}
        soon = s.execute(
            select(func.count())
            .select_from(ChecklistItem)
            .where(
                ChecklistItem.expires_on.is_not(None),
                ChecklistItem.expires_on <= func.current_date() + 30,
            )
        ).scalar_one()
        return {
            "by_status": counts,
            "awaiting_review": counts.get("submitted", 0) + counts.get("in_review", 0),
            "documents_expiring_within_30_days": int(soon),
        }
