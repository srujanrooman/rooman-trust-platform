"""Data protection impact assessments (DPIA) and a deterministic screening aid.

The screener only flags processing records that look like they need a DPIA. A drafted DPIA
is a starting point; the assessment itself and the approval are human work. Approval needs
``privacy.decision.sign`` (human only).
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.depth_models import PrivacyDpia
from trust.modules.privacy_compliance.models import ProcessingRecord
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

LEVELS = ("low", "medium", "high")
SCREEN_VERSION = "dpia-screen-v1"
SENSITIVE_TERMS = (
    "health",
    "medical",
    "biometric",
    "genetic",
    "financial",
    "payment",
    "religio",
    "politic",
    "sexual",
    "criminal",
    "caste",
    "aadhaar",
    "passport",
    "government id",
)
VULNERABLE_TERMS = ("child", "minor", "student", "patient")
MAX_RISKS = 50


def _now() -> datetime:
    return datetime.now(UTC)


def _guard(p: Principal, permission: str) -> None:
    if p.user_kind == "external":
        raise Forbidden("External users cannot access privacy resources")
    authorize(p, permission)


def _audit(s: Session, p: Principal, action: str, rid: uuid.UUID, meta: dict[str, Any]) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=action,
        resource_kind="privacy_dpia",
        resource_id=rid,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=meta,
    )


def screen_record(rec: ProcessingRecord) -> dict[str, Any]:
    """Pure, explainable screening of one processing record."""
    cats = [str(c).lower() for c in (rec.data_categories or [])]
    subjects = [str(c).lower() for c in (rec.data_subjects or [])]
    sensitive = sorted({t for t in SENSITIVE_TERMS if any(t in c for c in cats)})
    vulnerable = sorted({t for t in VULNERABLE_TERMS if any(t in s for s in subjects)})
    triggers: list[dict[str, str]] = []
    if sensitive:
        triggers.append({"trigger": "sensitive_categories", "detail": ", ".join(sensitive)})
    if vulnerable:
        triggers.append({"trigger": "vulnerable_subjects", "detail": ", ".join(vulnerable)})
    if rec.data_classification == "restricted":
        triggers.append({"trigger": "restricted_classification", "detail": "classified restricted"})
    if rec.cross_border_transfer:
        detail = "safeguards recorded" if rec.transfer_safeguards else "no safeguards recorded"
        triggers.append({"trigger": "cross_border_transfer", "detail": detail})
    if rec.lawful_basis == "consent" and not rec.consent_mechanism:
        triggers.append({"trigger": "consent_without_mechanism", "detail": "no mechanism recorded"})
    strong = bool(sensitive or vulnerable)
    return {
        "likely_required": strong or len(triggers) >= 2,
        "triggers": triggers,
        "method": SCREEN_VERSION,
    }


def _view(d: PrivacyDpia) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "processing_record_id": str(d.processing_record_id),
        "title": d.title,
        "status": d.status,
        "origin": d.origin,
        "screening": d.screening,
        "risks": d.risks,
        "residual_risk": d.residual_risk,
        "conclusion": d.conclusion,
        "created_by": str(d.created_by),
        "submitted_at": d.submitted_at.isoformat() if d.submitted_at else None,
        "decided_by": str(d.decided_by) if d.decided_by else None,
        "decided_at": d.decided_at.isoformat() if d.decided_at else None,
        "decision_reason": d.decision_reason,
        "created_at": d.created_at.isoformat() if d.created_at else None,
    }


def _load(s: Session, p: Principal, dpia_id: uuid.UUID, *, lock: bool = False) -> PrivacyDpia:
    stmt = select(PrivacyDpia).where(
        PrivacyDpia.id == dpia_id, PrivacyDpia.tenant_id == p.tenant_id
    )
    row = s.scalar(stmt.with_for_update() if lock else stmt)
    if row is None:
        raise NotFound("DPIA not found")
    return row


def screening_report(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    """Active processing records with their screening result and any DPIA status."""
    _guard(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        records = list(
            s.scalars(
                select(ProcessingRecord)
                .where(
                    ProcessingRecord.tenant_id == p.tenant_id, ProcessingRecord.status == "active"
                )
                .order_by(ProcessingRecord.record_key)
            )
        )
        dpias: dict[uuid.UUID, list[PrivacyDpia]] = {}
        for d in s.scalars(select(PrivacyDpia).where(PrivacyDpia.tenant_id == p.tenant_id)):
            dpias.setdefault(d.processing_record_id, []).append(d)
        out = []
        for r in records:
            res = screen_record(r)
            mine = dpias.get(r.id, [])
            out.append(
                {
                    "record_id": str(r.id),
                    "record_key": r.record_key,
                    "name": r.name,
                    **res,
                    "open_dpia_id": next(
                        (str(d.id) for d in mine if d.status in ("draft", "submitted")), None
                    ),
                    "approved_dpia_id": next(
                        (str(d.id) for d in mine if d.status == "approved"), None
                    ),
                }
            )
        return out


def create_dpia(
    ctx: PlatformContext,
    p: Principal,
    *,
    processing_record_id: uuid.UUID,
    title: str | None = None,
    origin: str = "human",
) -> dict[str, Any]:
    _guard(p, "privacy.dpia.manage")
    if origin not in ("human", "ai"):
        raise ValidationFailed("invalid origin")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rec = s.scalar(
            select(ProcessingRecord).where(
                ProcessingRecord.id == processing_record_id,
                ProcessingRecord.tenant_id == p.tenant_id,
            )
        )
        if rec is None:
            raise NotFound("processing record not found")
        if rec.status == "retired":
            raise Conflict("processing record is retired")
        open_one = s.scalar(
            select(PrivacyDpia.id).where(
                PrivacyDpia.processing_record_id == rec.id,
                PrivacyDpia.status.in_(("draft", "submitted")),
            )
        )
        if open_one is not None:
            raise Conflict("an open DPIA already exists for this processing record")
        now = _now()
        row = PrivacyDpia(
            tenant_id=p.tenant_id,
            processing_record_id=rec.id,
            title=((title or "").strip() or f"DPIA: {rec.name}")[:200],
            status="draft",
            origin=origin,
            screening=screen_record(rec),
            risks=[],
            created_by=p.user_id,
            created_at=now,
            updated_at=now,
        )
        s.add(row)
        try:
            s.flush()
        except IntegrityError as exc:
            raise Conflict("an open DPIA already exists for this processing record") from exc
        _audit(s, p, "privacy.dpia.drafted", row.id, {"origin": origin})
        return _view(row)


def _clean_risks(risks: list[dict[str, Any]]) -> list[dict[str, str]]:
    if len(risks) > MAX_RISKS:
        raise ValidationFailed(f"at most {MAX_RISKS} risks")
    out = []
    for i, r in enumerate(risks, start=1):
        risk = str(r.get("risk", "")).strip()
        mit = str(r.get("mitigation", "")).strip()
        lik, sev = str(r.get("likelihood", "")), str(r.get("severity", ""))
        if not risk or not mit:
            raise ValidationFailed(f"risk {i}: risk and mitigation are required")
        if lik not in LEVELS or sev not in LEVELS:
            raise ValidationFailed(f"risk {i}: likelihood and severity must be low, medium or high")
        out.append(
            {"risk": risk[:300], "likelihood": lik, "severity": sev, "mitigation": mit[:500]}
        )
    return out


def update_dpia(
    ctx: PlatformContext,
    p: Principal,
    dpia_id: uuid.UUID,
    *,
    risks: list[dict[str, Any]] | None = None,
    residual_risk: str | None = None,
    conclusion: str | None = None,
) -> dict[str, Any]:
    _guard(p, "privacy.dpia.manage")
    if residual_risk is not None and residual_risk not in LEVELS:
        raise ValidationFailed("residual_risk must be low, medium or high")
    cleaned = _clean_risks(risks) if risks is not None else None
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, dpia_id, lock=True)
        if row.status != "draft":
            raise Conflict(f"DPIA is {row.status}; only a draft can be edited")
        if cleaned is not None:
            row.risks = cleaned
        if residual_risk is not None:
            row.residual_risk = residual_risk
        if conclusion is not None:
            row.conclusion = conclusion.strip()[:4000] or None
        row.updated_at = _now()
        _audit(s, p, "privacy.dpia.updated", row.id, {})
        return _view(row)


def submit_dpia(ctx: PlatformContext, p: Principal, dpia_id: uuid.UUID) -> dict[str, Any]:
    _guard(p, "privacy.dpia.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, dpia_id, lock=True)
        if row.status != "draft":
            raise Conflict(f"DPIA is {row.status}")
        missing = [
            n
            for n, ok in (
                ("risks", bool(row.risks)),
                ("residual_risk", bool(row.residual_risk)),
                ("conclusion", bool(row.conclusion)),
            )
            if not ok
        ]
        if missing:
            raise ValidationFailed("DPIA is incomplete", missing=missing)
        row.status = "submitted"
        row.submitted_at = row.updated_at = _now()
        _audit(s, p, "privacy.dpia.submitted", row.id, {})
        return _view(row)


def decide_dpia(
    ctx: PlatformContext,
    p: Principal,
    dpia_id: uuid.UUID,
    *,
    decision: str,
    reason: str | None,
) -> dict[str, Any]:
    _guard(p, "privacy.decision.sign")  # human only
    if decision not in ("approved", "rejected"):
        raise ValidationFailed("decision must be approved or rejected")
    if decision == "rejected" and not (reason and reason.strip()):
        raise ValidationFailed("a reason is required to reject a DPIA")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = _load(s, p, dpia_id, lock=True)
        if row.status != "submitted":
            raise Conflict(f"DPIA is {row.status}; only a submitted DPIA can be decided")
        row.status = decision
        row.decided_by, row.decided_at = p.user_id, _now()
        row.decision_reason = reason.strip()[:1000] if reason else None
        row.updated_at = _now()
        _audit(s, p, f"privacy.dpia.{decision}", row.id, {"outcome": decision})
        return _view(row)


def get_dpia(ctx: PlatformContext, p: Principal, dpia_id: uuid.UUID) -> dict[str, Any]:
    _guard(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        return _view(_load(s, p, dpia_id))


def list_dpias(
    ctx: PlatformContext, p: Principal, *, status: str | None = None
) -> list[dict[str, Any]]:
    _guard(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(PrivacyDpia).where(PrivacyDpia.tenant_id == p.tenant_id)
        if status:
            stmt = stmt.where(PrivacyDpia.status == status)
        return [
            _view(d) for d in s.scalars(stmt.order_by(PrivacyDpia.created_at.desc()).limit(200))
        ]
