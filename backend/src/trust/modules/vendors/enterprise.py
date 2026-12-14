"""Vendors Slice 3: enterprise lifecycle, due diligence, configurable risk, remediations & incidents."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text

from trust.modules.vendors.models import (
    RiskAssessment,
    Vendor,
    VendorContact,
    VendorDueDiligenceAssessment,
    VendorIncident,
    VendorRemediationTask,
    VendorRiskConfig,
)
from trust.modules.vendors.service import _audit, _check, _event, _scope, _tax_hash
from trust.platform.audit.models import AuditEvent
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.security_audit.service import record_security_event
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, NotFound, ValidationFailed

VALID_DOMAINS = frozenset({"security", "privacy", "legal", "financial", "operational"})
VALID_REMEDIATION_STATUSES = frozenset({"open", "in_progress", "mitigated", "accepted", "closed"})
VALID_SEVERITIES = frozenset({"low", "medium", "high", "critical"})
VALID_INCIDENT_STATUSES = frozenset({"open", "investigating", "resolved", "closed"})


def _now() -> datetime:
    return datetime.now(UTC)


def _safe_csv_cell(val: str | None) -> str:
    s = "" if val is None else str(val)
    return f"'{s}" if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s


def _score_to_tier(score: int) -> str:
    if score >= 75:
        return "critical"
    if score >= 50:
        return "high"
    if score >= 25:
        return "medium"
    return "low"


# ------------------------------------------------------------------ Search, Duplicates, Import/Export


def search_vendors(
    ctx: PlatformContext,
    p: Principal,
    *,
    q: str | None = None,
    status: str | None = None,
    risk_tier: str | None = None,
    category: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    bounded_limit = max(1, min(limit, 100))
    bounded_offset = max(0, offset)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(Vendor)
        if status:
            stmt = stmt.where(Vendor.status == status.strip())
        if risk_tier:
            stmt = stmt.where(Vendor.risk_tier == risk_tier.strip())
        if category:
            stmt = stmt.where(Vendor.category == category.strip())
        if q and q.strip():
            pat = f"%{q.strip()}%"
            stmt = stmt.where(Vendor.legal_name.ilike(pat) | Vendor.display_name.ilike(pat))
        total = s.scalar(select(func.count()).select_from(stmt.subquery())) or 0
        rows = s.scalars(
            stmt.order_by(Vendor.created_at.desc()).limit(bounded_limit).offset(bounded_offset)
        ).all()
        return {
            "total": int(total),
            "items": [
                {
                    "id": str(v.id),
                    "legal_name": v.legal_name,
                    "display_name": v.display_name,
                    "category": v.category,
                    "country": v.country,
                    "entity_type": v.entity_type,
                    "tags": list(v.tags or []),
                    "risk_tier": v.risk_tier,
                    "status": v.status,
                    "next_reassessment_on": (
                        v.next_reassessment_on.isoformat() if v.next_reassessment_on else None
                    ),
                    "created_at": v.created_at.isoformat(),
                }
                for v in rows
            ],
        }


def find_duplicate_vendors(
    ctx: PlatformContext,
    p: Principal,
    *,
    legal_name: str,
    tax_id: str | None = None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    clean_name = legal_name.strip().lower()
    if len(clean_name) < 2:
        raise ValidationFailed("legal_name must be at least 2 characters")
    tax_hash = _tax_hash(ctx, tax_id)[0] if tax_id and tax_id.strip() else None

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        candidates = s.scalars(select(Vendor)).all()
        matches: list[dict[str, Any]] = []
        for v in candidates:
            name_match = v.legal_name.strip().lower() == clean_name
            tax_match = bool(tax_hash and v.tax_id_hash and v.tax_id_hash == tax_hash)
            if name_match or tax_match:
                matches.append(
                    {
                        "id": str(v.id),
                        "legal_name": v.legal_name,
                        "status": v.status,
                        "match_reason": "tax_id" if tax_match else "legal_name",
                    }
                )
        return {"duplicates": matches}


def bulk_import_vendors_csv(ctx: PlatformContext, p: Principal, *, csv_text: str) -> dict[str, Any]:
    _check(ctx, p, "vendor.manage")
    reader = csv.DictReader(io.StringIO(csv_text))
    rows = list(reader)
    if len(rows) > 200:
        raise ValidationFailed("bulk import supports at most 200 rows per request")

    imported = 0
    skipped_duplicates = 0
    errors: list[dict[str, Any]] = []

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        existing_names = {n.strip().lower() for n in s.scalars(select(Vendor.legal_name)).all()}
        for idx, row in enumerate(rows, start=1):
            legal_name = (row.get("legal_name") or "").strip()
            contact_name = (row.get("contact_name") or "").strip()
            contact_email = (row.get("contact_email") or "").strip()
            if len(legal_name) < 2 or not contact_name or "@" not in contact_email:
                errors.append(
                    {"row": idx, "error": "invalid legal_name/contact_name/contact_email"}
                )
                continue
            if legal_name.lower() in existing_names:
                skipped_duplicates += 1
                continue
            entity_type = (row.get("entity_type") or "organization").strip().lower()
            if entity_type not in ("organization", "individual"):
                entity_type = "organization"
            v = Vendor(
                tenant_id=p.tenant_id,
                legal_name=legal_name[:300],
                display_name=((row.get("display_name") or "").strip() or None),
                category=((row.get("category") or "").strip() or None),
                country=((row.get("country") or "").strip().upper()[:2] or None),
                entity_type=entity_type,
                status="draft",
                created_by=p.user_id,
            )
            s.add(v)
            s.flush()
            s.add(
                VendorContact(
                    tenant_id=p.tenant_id,
                    vendor_id=v.id,
                    name=contact_name[:200],
                    email=contact_email[:320],
                    is_primary=True,
                )
            )
            existing_names.add(legal_name.lower())
            imported += 1
        _audit(
            s,
            p,
            "vendor.bulk_imported",
            "tenant",
            p.tenant_id,
            meta={
                "imported": imported,
                "skipped_duplicates": skipped_duplicates,
                "errors": len(errors),
            },
        )
        s.flush()
    return {
        "imported": imported,
        "skipped_duplicates": skipped_duplicates,
        "errors": errors,
    }


def export_vendors_csv(ctx: PlatformContext, p: Principal) -> bytes:
    _check(ctx, p, "vendor.read")
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "legal_name",
            "display_name",
            "entity_type",
            "category",
            "country",
            "risk_tier",
            "status",
        ]
    )
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        for v in s.scalars(select(Vendor).order_by(Vendor.created_at.desc()).limit(2000)).all():
            writer.writerow(
                [
                    str(v.id),
                    _safe_csv_cell(v.legal_name),
                    _safe_csv_cell(v.display_name),
                    _safe_csv_cell(v.entity_type),
                    _safe_csv_cell(v.category),
                    _safe_csv_cell(v.country),
                    _safe_csv_cell(v.risk_tier),
                    _safe_csv_cell(v.status),
                ]
            )
    return buf.getvalue().encode("utf-8")


# ------------------------------------------------------------------ Contacts, Offboarding, Timeline


def list_contacts(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> list[dict[str, Any]]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        rows = s.scalars(select(VendorContact).where(VendorContact.vendor_id == vendor_id)).all()
        return [
            {
                "id": str(c.id),
                "name": c.name,
                "email": c.email,
                "phone": c.phone,
                "is_primary": c.is_primary,
            }
            for c in rows
        ]


def add_contact(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    *,
    name: str,
    email: str,
    phone: str | None = None,
    is_primary: bool = False,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.profile.update")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        if is_primary:
            for existing in s.scalars(
                select(VendorContact).where(VendorContact.vendor_id == vendor_id)
            ).all():
                existing.is_primary = False
        c = VendorContact(
            tenant_id=p.tenant_id,
            vendor_id=vendor_id,
            name=name.strip()[:200],
            email=email.strip()[:320],
            phone=phone.strip()[:40] if phone else None,
            is_primary=is_primary,
        )
        s.add(c)
        s.flush()
        return {
            "id": str(c.id),
            "name": c.name,
            "email": c.email,
            "phone": c.phone,
            "is_primary": c.is_primary,
        }


def delete_contact(
    ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID, contact_id: uuid.UUID
) -> dict[str, Any]:
    _check(ctx, p, "vendor.profile.update")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        c = s.get(VendorContact, contact_id)
        if c is None or c.vendor_id != vendor_id:
            raise NotFound("vendor contact not found")
        s.delete(c)
        s.flush()
        return {"deleted": True}


def offboard_vendor(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    *,
    reason: str,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.approve")
    clean_reason = reason.strip()
    if len(clean_reason) < 5:
        raise ValidationFailed("offboarding reason must be at least 5 characters")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        if v.status == "offboarded":
            raise Conflict("vendor is already offboarded")
        active_contracts = int(
            s.scalar(
                text("SELECT count(*) FROM contract WHERE vendor_id = :vid AND status = 'active'"),
                {"vid": vendor_id},
            )
            or 0
        )
        now = _now()
        v.status = "offboarded"
        v.status_reason = clean_reason[:1000]
        v.offboarded_at = now
        v.updated_at = now
        _audit(
            s,
            p,
            "vendor.offboarded",
            "vendor",
            v.id,
            meta={"reason": clean_reason, "active_contracts": int(active_contracts)},
        )
        _event(s, p, "vendor.onboarding.suspended", v)
        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="vendor",
            action="vendor.offboarded",
            severity="medium",
            resource_kind="vendor",
            resource_id=str(v.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"active_contracts": int(active_contracts)},
        )
        s.flush()
        return {
            "id": str(v.id),
            "status": v.status,
            "offboarded_at": now.isoformat(),
            "active_contracts_warning": int(active_contracts),
        }


def get_vendor_timeline(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        events = s.scalars(
            select(AuditEvent)
            .where(AuditEvent.resource_kind == "vendor", AuditEvent.resource_id == vendor_id)
            .order_by(AuditEvent.occurred_at.desc())
            .limit(50)
        ).all()
        return {
            "items": [
                {
                    "id": str(e.id),
                    "action": e.action,
                    "outcome": e.outcome,
                    "occurred_at": e.occurred_at.isoformat(),
                    "metadata": dict(e.event_metadata or {}),
                }
                for e in events
            ]
        }


# ------------------------------------------------------------------ Due Diligence (Forms Integration)


def list_assessments(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    today = date.today()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        rows = s.scalars(
            select(VendorDueDiligenceAssessment)
            .where(VendorDueDiligenceAssessment.vendor_id == vendor_id)
            .order_by(VendorDueDiligenceAssessment.created_at.desc())
        ).all()
        return {
            "items": [
                {
                    "id": str(a.id),
                    "domain": a.domain,
                    "title": a.title,
                    "form_id": str(a.form_id) if a.form_id else None,
                    "submission_id": str(a.submission_id) if a.submission_id else None,
                    "status": (
                        "overdue"
                        if a.status == "assigned" and a.due_on and a.due_on < today
                        else a.status
                    ),
                    "version_no": a.version_no,
                    "due_on": a.due_on.isoformat() if a.due_on else None,
                    "reviewer_comment": a.reviewer_comment,
                    "created_at": a.created_at.isoformat(),
                }
                for a in rows
            ]
        }


def assign_assessment(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    *,
    domain: str,
    title: str,
    form_id: uuid.UUID | None = None,
    due_on: date | None = None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.verify")
    clean_domain = domain.strip().lower()
    if clean_domain not in VALID_DOMAINS:
        raise ValidationFailed(f"domain must be one of {sorted(VALID_DOMAINS)}")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        if form_id is not None:
            frm_id = s.scalar(text("SELECT id FROM form WHERE id = :fid"), {"fid": form_id})
            if frm_id is None:
                raise NotFound("form template not found")
        a = VendorDueDiligenceAssessment(
            tenant_id=p.tenant_id,
            vendor_id=vendor_id,
            domain=clean_domain,
            title=title.strip()[:200],
            form_id=form_id,
            status="assigned",
            due_on=due_on,
            created_by=p.user_id,
        )
        s.add(a)
        _audit(
            s,
            p,
            "vendor.assessment.assigned",
            "vendor",
            vendor_id,
            meta={"domain": clean_domain, "title": a.title},
        )
        s.flush()
        return {
            "id": str(a.id),
            "domain": a.domain,
            "title": a.title,
            "form_id": str(a.form_id) if a.form_id else None,
            "status": a.status,
            "version_no": a.version_no,
            "due_on": a.due_on.isoformat() if a.due_on else None,
        }


def review_assessment(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    assessment_id: uuid.UUID,
    *,
    decision: str,
    comment: str | None = None,
    submission_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.verify")
    clean_dec = decision.strip().lower()
    if clean_dec not in ("submitted", "approved", "rejected", "reassess"):
        raise ValidationFailed("decision must be submitted, approved, rejected, or reassess")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        a = s.get(VendorDueDiligenceAssessment, assessment_id)
        if a is None or a.vendor_id != vendor_id:
            raise NotFound("assessment not found")
        if submission_id is not None:
            a.submission_id = submission_id
        if clean_dec == "reassess":
            a.status = "assigned"
            a.version_no += 1
        else:
            a.status = clean_dec
        if comment is not None:
            a.reviewer_comment = comment.strip()[:1000]
        a.reviewed_by = p.user_id
        a.reviewed_at = _now()
        _audit(
            s,
            p,
            f"vendor.assessment.{clean_dec}",
            "vendor",
            vendor_id,
            meta={"assessment_id": str(a.id), "version_no": a.version_no},
        )
        s.flush()
        return {
            "id": str(a.id),
            "status": a.status,
            "version_no": a.version_no,
            "reviewer_comment": a.reviewer_comment,
        }


# ------------------------------------------------------------------ Configurable Risk & Remediations


def get_risk_config(ctx: PlatformContext, p: Principal) -> dict[str, float]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        cfg = s.scalars(select(VendorRiskConfig)).first()
        if cfg is None:
            return {
                "security_weight": 0.30,
                "privacy_weight": 0.25,
                "legal_weight": 0.15,
                "financial_weight": 0.15,
                "operational_weight": 0.15,
            }
        return {
            "security_weight": cfg.security_weight,
            "privacy_weight": cfg.privacy_weight,
            "legal_weight": cfg.legal_weight,
            "financial_weight": cfg.financial_weight,
            "operational_weight": cfg.operational_weight,
        }


def update_risk_config(
    ctx: PlatformContext,
    p: Principal,
    *,
    security_weight: float,
    privacy_weight: float,
    legal_weight: float,
    financial_weight: float,
    operational_weight: float,
) -> dict[str, float]:
    _check(ctx, p, "tenant.admin")
    total = security_weight + privacy_weight + legal_weight + financial_weight + operational_weight
    if abs(total - 1.0) > 0.01:
        raise ValidationFailed("risk category weights must sum to 1.0")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        cfg = s.scalars(select(VendorRiskConfig)).first()
        if cfg is None:
            cfg = VendorRiskConfig(tenant_id=p.tenant_id)
            s.add(cfg)
        cfg.security_weight = security_weight
        cfg.privacy_weight = privacy_weight
        cfg.legal_weight = legal_weight
        cfg.financial_weight = financial_weight
        cfg.operational_weight = operational_weight
        cfg.updated_at = _now()
        s.flush()
        return {
            "security_weight": cfg.security_weight,
            "privacy_weight": cfg.privacy_weight,
            "legal_weight": cfg.legal_weight,
            "financial_weight": cfg.financial_weight,
            "operational_weight": cfg.operational_weight,
        }


def run_enterprise_risk_assessment(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    *,
    likelihood: int = 3,
    impact: int = 3,
    category_scores: dict[str, int] | None = None,
    reassessment_interval_days: int | None = None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.verify")
    if not (1 <= likelihood <= 5 and 1 <= impact <= 5):
        raise ValidationFailed("likelihood and impact must be between 1 and 5")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        v = _scope(s, p, vendor_id)
        cfg = s.scalars(select(VendorRiskConfig)).first()
        weights = {
            "security": cfg.security_weight if cfg else 0.30,
            "privacy": cfg.privacy_weight if cfg else 0.25,
            "legal": cfg.legal_weight if cfg else 0.15,
            "financial": cfg.financial_weight if cfg else 0.15,
            "operational": cfg.operational_weight if cfg else 0.15,
        }
        cats = {k: max(0, min(100, int((category_scores or {}).get(k, 40)))) for k in weights}
        weighted_cat = sum(cats[k] * weights[k] for k in weights)
        matrix_score = round((likelihood * impact / 25.0) * 100)
        inherent_score = max(0, min(100, round(0.5 * matrix_score + 0.5 * weighted_cat)))

        # Residual risk decreases by 5 points per mitigated/closed remediation (capped at 30)
        mitigated_count = (
            s.scalar(
                select(func.count())
                .select_from(VendorRemediationTask)
                .where(
                    VendorRemediationTask.vendor_id == vendor_id,
                    VendorRemediationTask.status.in_(["mitigated", "closed"]),
                )
            )
            or 0
        )
        credit = min(30, int(mitigated_count) * 5)
        residual_score = max(0, inherent_score - credit)
        tier = _score_to_tier(residual_score)

        factors = [
            {"code": f"category_{k}", "weight": weights[k], "score": cats[k]} for k in weights
        ] + [
            {
                "code": "likelihood_impact_matrix",
                "likelihood": likelihood,
                "impact": impact,
                "score": matrix_score,
            },
            {
                "code": "mitigation_credit",
                "mitigated_tasks": int(mitigated_count),
                "credit": -credit,
            },
        ]

        ra = RiskAssessment(
            tenant_id=p.tenant_id,
            vendor_id=vendor_id,
            score=residual_score,
            tier=tier,
            factors=factors,
            method="weighted_matrix_v1",
            likelihood=likelihood,
            impact=impact,
            inherent_score=inherent_score,
            residual_score=residual_score,
            category_scores=cats,
            created_by=p.user_id,
        )
        s.add(ra)
        v.risk_tier = tier
        if reassessment_interval_days is not None and reassessment_interval_days >= 30:
            v.reassessment_interval_days = reassessment_interval_days
        v.next_reassessment_on = date.today() + timedelta(days=v.reassessment_interval_days)
        _audit(
            s,
            p,
            "vendor.risk.assessed",
            "vendor",
            vendor_id,
            meta={"inherent": inherent_score, "residual": residual_score, "tier": tier},
        )
        if tier in ("high", "critical"):
            record_security_event(
                s,
                ctx,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                actor_kind=p.kind,
                category="vendor",
                action="vendor.risk.high_detected",
                severity=tier,
                resource_kind="vendor",
                resource_id=str(vendor_id),
                outcome="ok",
                correlation_id=p.correlation_id,
                metadata={"residual_score": residual_score, "tier": tier},
            )
        s.flush()
        return {
            "id": str(ra.id),
            "inherent_score": inherent_score,
            "residual_score": residual_score,
            "tier": tier,
            "likelihood": likelihood,
            "impact": impact,
            "category_scores": cats,
            "next_reassessment_on": v.next_reassessment_on.isoformat(),
            "factors": factors,
        }


def accept_vendor_risk(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    *,
    assessment_id: uuid.UUID,
    justification: str,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.approve")
    clean_j = justification.strip()
    if len(clean_j) < 10:
        raise ValidationFailed("risk acceptance justification must be at least 10 characters")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        ra = s.get(RiskAssessment, assessment_id)
        if ra is None or ra.vendor_id != vendor_id:
            raise NotFound("risk assessment not found")
        now = _now()
        ra.accepted_by = p.user_id
        ra.accepted_at = now
        ra.acceptance_justification = clean_j[:1000]
        _audit(
            s,
            p,
            "vendor.risk.accepted",
            "vendor",
            vendor_id,
            meta={"assessment_id": str(ra.id), "tier": ra.tier},
        )
        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="vendor",
            action="vendor.risk.accepted",
            severity="high" if ra.tier in ("high", "critical") else "medium",
            resource_kind="risk_assessment",
            resource_id=str(ra.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"vendor_id": str(vendor_id), "tier": ra.tier},
        )
        s.flush()
        return {
            "id": str(ra.id),
            "accepted_by": str(p.user_id),
            "accepted_at": now.isoformat(),
            "acceptance_justification": ra.acceptance_justification,
        }


def list_remediations(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        rows = s.scalars(
            select(VendorRemediationTask)
            .where(VendorRemediationTask.vendor_id == vendor_id)
            .order_by(VendorRemediationTask.created_at.desc())
        ).all()
        return {
            "items": [
                {
                    "id": str(r.id),
                    "title": r.title,
                    "category": r.category,
                    "severity": r.severity,
                    "status": r.status,
                    "due_on": r.due_on.isoformat() if r.due_on else None,
                    "mitigation_note": r.mitigation_note,
                }
                for r in rows
            ]
        }


def create_remediation(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    *,
    title: str,
    category: str = "security",
    severity: str = "medium",
    due_on: date | None = None,
    mitigation_note: str | None = None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.verify")
    if severity not in VALID_SEVERITIES:
        raise ValidationFailed("invalid severity")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        r = VendorRemediationTask(
            tenant_id=p.tenant_id,
            vendor_id=vendor_id,
            title=title.strip()[:200],
            category=category.strip()[:32],
            severity=severity,
            status="open",
            due_on=due_on,
            mitigation_note=mitigation_note.strip()[:1000] if mitigation_note else None,
            created_by=p.user_id,
        )
        s.add(r)
        s.flush()
        return {
            "id": str(r.id),
            "title": r.title,
            "category": r.category,
            "severity": r.severity,
            "status": r.status,
            "due_on": r.due_on.isoformat() if r.due_on else None,
        }


def update_remediation(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    remediation_id: uuid.UUID,
    *,
    status: str,
    mitigation_note: str | None = None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.verify")
    if status not in VALID_REMEDIATION_STATUSES:
        raise ValidationFailed("invalid remediation status")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        r = s.get(VendorRemediationTask, remediation_id)
        if r is None or r.vendor_id != vendor_id:
            raise NotFound("remediation task not found")
        r.status = status
        if mitigation_note is not None:
            r.mitigation_note = mitigation_note.strip()[:1000]
        r.updated_at = _now()
        s.flush()
        return {"id": str(r.id), "status": r.status, "mitigation_note": r.mitigation_note}


# ------------------------------------------------------------------ Contracts, Evidence & Incidents


def list_vendor_contracts(
    ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID
) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        rows = (
            s.execute(
                text(
                    "SELECT id, title, contract_type, status, end_on, renewal_on "
                    "FROM contract WHERE vendor_id = :vid ORDER BY updated_at DESC"
                ),
                {"vid": vendor_id},
            )
            .mappings()
            .all()
        )
        return {
            "items": [
                {
                    "id": str(c["id"]),
                    "title": c["title"],
                    "contract_type": c["contract_type"],
                    "status": c["status"],
                    "end_on": c["end_on"].isoformat() if c["end_on"] else None,
                    "renewal_on": c["renewal_on"].isoformat() if c["renewal_on"] else None,
                }
                for c in rows
            ]
        }


def list_incidents(ctx: PlatformContext, p: Principal, vendor_id: uuid.UUID) -> dict[str, Any]:
    _check(ctx, p, "vendor.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        rows = s.scalars(
            select(VendorIncident)
            .where(VendorIncident.vendor_id == vendor_id)
            .order_by(VendorIncident.created_at.desc())
        ).all()
        return {
            "items": [
                {
                    "id": str(i.id),
                    "title": i.title,
                    "severity": i.severity,
                    "status": i.status,
                    "sla_breach": i.sla_breach,
                    "summary": i.summary,
                    "reported_on": i.reported_on.isoformat(),
                }
                for i in rows
            ]
        }


def create_incident(
    ctx: PlatformContext,
    p: Principal,
    vendor_id: uuid.UUID,
    *,
    title: str,
    severity: str = "medium",
    sla_breach: bool = False,
    summary: str | None = None,
) -> dict[str, Any]:
    _check(ctx, p, "vendor.verify")
    if severity not in VALID_SEVERITIES:
        raise ValidationFailed("invalid incident severity")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _scope(s, p, vendor_id)
        inc = VendorIncident(
            tenant_id=p.tenant_id,
            vendor_id=vendor_id,
            title=title.strip()[:200],
            severity=severity,
            status="open",
            sla_breach=sla_breach,
            summary=summary.strip()[:2000] if summary else None,
            created_by=p.user_id,
        )
        s.add(inc)
        _audit(
            s,
            p,
            "vendor.incident.reported",
            "vendor",
            vendor_id,
            meta={"severity": severity, "sla_breach": sla_breach},
        )
        if severity in ("high", "critical") or sla_breach:
            record_security_event(
                s,
                ctx,
                tenant_id=p.tenant_id,
                actor_id=p.user_id,
                actor_kind=p.kind,
                category="vendor",
                action="vendor.incident.reported",
                severity=severity,
                resource_kind="vendor_incident",
                resource_id=str(inc.id),
                outcome="ok",
                correlation_id=p.correlation_id,
                metadata={"vendor_id": str(vendor_id), "sla_breach": sla_breach},
            )
        s.flush()
        return {
            "id": str(inc.id),
            "title": inc.title,
            "severity": inc.severity,
            "status": inc.status,
            "sla_breach": inc.sla_breach,
            "reported_on": inc.reported_on.isoformat(),
        }
