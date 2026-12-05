"""Read-only Vendor subject authorization & safe context adapter for Trust AI (no eligibility changes)."""

from __future__ import annotations

import uuid
from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.engine import Engine

from trust.modules.vendors import risk
from trust.modules.vendors.models import ChecklistItem, Vendor, VendorDocument
from trust.shared.ai_ports import ActorSnapshot
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

VENDOR_APPLY_ALLOWLIST = frozenset({"vendor_document_extraction"})


def authorize_and_summarize_vendor(
    engine: Engine,
    actor: ActorSnapshot,
    vendor_id: uuid.UUID,
) -> dict[str, Any]:
    """Authorize caller for `vendor_id` and return safe, non-secret onboarding context."""
    if "vendor.read" not in actor.permissions:
        raise Forbidden("missing permission", required="vendor.read")
    with tenant_session(actor.tenant_id, engine, actor.user_id) as s:
        v = s.get(Vendor, vendor_id)
        if v is None:
            raise NotFound("vendor not found")
        if actor.user_kind == "external" and actor.vendor_id != v.id:
            raise Forbidden("external account cannot access another vendor")

        items = list(
            s.execute(select(ChecklistItem).where(ChecklistItem.vendor_id == v.id)).scalars()
        )
        missing, expired, soon = risk.gaps_for(
            [(i.requirement_key, i.mandatory, i.status, i.expires_on) for i in items],
            date.today(),
        )
        docs = list(
            s.execute(select(VendorDocument).where(VendorDocument.vendor_id == v.id)).scalars()
        )
        rejected_count = sum(1 for d in docs if d.status == "rejected")
        released_docs = [
            {
                "document_id": str(d.id),
                "doc_type": d.doc_type,
                "sha256": d.sha256,
            }
            for d in docs
            if d.status == "released"
        ]
        return {
            "vendor_id": str(v.id),
            "legal_name": v.legal_name,
            "country": v.country,
            "category": v.category,
            "status": v.status,
            "missing_mandatory": missing,
            "expired": expired,
            "expiring_soon": soon,
            "rejected_documents": rejected_count,
            "released_documents": released_docs,
        }


def apply_vendor_ai_result(
    session: Any,
    actor: ActorSnapshot,
    *,
    task_key: str,
    subject_kind: str,
    subject_id: uuid.UUID,
    source_document_ids: tuple[uuid.UUID, ...],
    payload: dict[str, Any],
) -> bool:
    """Apply human-accepted AI suggestion to a Vendor checklist item inside the caller's transaction.

    Strictly restricted to `VENDOR_APPLY_ALLOWLIST`. Never changes `vendor.status` or eligibility.
    """
    if task_key not in VENDOR_APPLY_ALLOWLIST:
        raise Forbidden(f"task '{task_key}' is not authorized to apply changes to vendor records")
    if "vendor.verify" not in actor.permissions:
        raise Forbidden("missing permission", required="vendor.verify")
    if actor.user_kind == "external":
        raise Forbidden("external accounts cannot apply AI verification updates")
    if subject_kind != "vendor":
        raise Forbidden("invalid subject_kind for vendor apply adapter")

    v = session.get(Vendor, subject_id)
    if v is None:
        raise NotFound("vendor not found")

    req_key = payload.get("requirement_key")
    expiry_raw = payload.get("expires_on")
    if (
        not isinstance(req_key, str)
        or not req_key.strip()
        or not isinstance(expiry_raw, str)
        or not expiry_raw.strip()
    ):
        raise ValidationFailed(
            "requirement_key and expires_on are required to apply vendor extraction"
        )

    try:
        parsed_expiry = date.fromisoformat(expiry_raw.strip())
    except ValueError as exc:
        raise ValidationFailed("expires_on must be a valid ISO date (YYYY-MM-DD)") from exc

    item = session.execute(
        select(ChecklistItem).where(
            ChecklistItem.vendor_id == v.id,
            ChecklistItem.requirement_key == req_key.strip(),
        )
    ).scalar_one_or_none()
    if item is None:
        raise NotFound("checklist item not found")

    if (
        not source_document_ids
        or item.document_id is None
        or item.document_id not in source_document_ids
    ):
        raise Conflict(
            "checklist item document is missing or does not match the job's authorized source documents"
        )

    doc = session.get(VendorDocument, item.document_id)
    if doc is None or doc.vendor_id != v.id or doc.status != "released":
        raise Conflict("source document is missing, replaced, or no longer released")

    if item.expires_on == parsed_expiry:
        raise Conflict("checklist item expiry date is already set to the requested value")

    item.expires_on = parsed_expiry
    return True
