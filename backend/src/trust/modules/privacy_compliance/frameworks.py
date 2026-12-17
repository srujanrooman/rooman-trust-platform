"""GRC framework catalogue, control-to-requirement mappings and evidence coverage.

Key rule: only *approved* mappings count towards coverage. A suggestion (human or AI) is
never evidence of compliance until a human holding ``grc.mapping.decide`` approves it.
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from trust.modules.privacy_compliance.compliance_reports import (
    ISO27001_CONTROLS,
    SOC2_CONTROLS,
)
from trust.modules.privacy_compliance.framework_models import (
    GrcControlMapping,
    GrcFramework,
    GrcRequirement,
)
from trust.modules.privacy_compliance.models import ComplianceControl, EvidenceItem
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal, authorize
from trust.platform.context import PlatformContext
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, ValidationFailed

SUGGEST_METHOD = "lexical-overlap-v1"
MIN_CONFIDENCE = 0.2
MAX_SUGGESTIONS_PER_REQUIREMENT = 3
MAX_REQUIREMENTS = 500

BUILTIN_PACKS: dict[str, tuple[str, str, list[dict[str, str]]]] = {
    "soc2": ("SOC 2 Trust Services Criteria", "2017", SOC2_CONTROLS),
    "iso27001": ("ISO/IEC 27001", "2013", ISO27001_CONTROLS),
}

_STOP = frozenset(
    [
        "the",
        "and",
        "for",
        "with",
        "that",
        "this",
        "from",
        "into",
        "over",
        "are",
        "was",
        "were",
        "been",
        "being",
        "have",
        "has",
        "had",
        "not",
        "but",
        "any",
        "all",
        "can",
        "may",
        "must",
        "will",
        "shall",
        "your",
        "their",
        "its",
        "our",
        "out",
        "per",
        "via",
        "use",
        "used",
        "using",
    ]
)


def _now() -> datetime:
    return datetime.now(UTC)


def _guard(p: Principal, permission: str) -> None:
    if p.user_kind == "external":
        raise Forbidden("External users cannot access compliance resources")
    authorize(p, permission)


def _audit(
    s: Session, p: Principal, action: str, kind: str, rid: uuid.UUID, meta: dict[str, Any]
) -> None:
    record_tenant_event(
        s,
        tenant_id=p.tenant_id,
        actor_id=p.user_id,
        actor_kind=p.kind,
        action=action,
        resource_kind=kind,
        resource_id=rid,
        outcome="success",
        correlation_id=p.correlation_id,
        metadata=meta,
    )


# --------------------------------------------------------------------------- views


def _framework_view(f: GrcFramework, requirement_count: int | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(f.id),
        "key": f.key,
        "name": f.name,
        "version": f.version,
        "source": f.source,
        "status": f.status,
        "evidence_max_age_days": f.evidence_max_age_days,
        "created_at": f.created_at.isoformat() if f.created_at else None,
    }
    if requirement_count is not None:
        out["requirement_count"] = requirement_count
    return out


def _requirement_view(r: GrcRequirement) -> dict[str, Any]:
    return {
        "id": str(r.id),
        "framework_id": str(r.framework_id),
        "ref": r.ref,
        "title": r.title,
        "category": r.category,
        "description": r.description,
    }


def _mapping_view(m: GrcControlMapping) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "control_id": str(m.control_id),
        "requirement_id": str(m.requirement_id),
        "status": m.status,
        "origin": m.origin,
        "method": m.method,
        "confidence": m.confidence,
        "rationale": m.rationale,
        "decided_by": str(m.decided_by) if m.decided_by else None,
        "decided_at": m.decided_at.isoformat() if m.decided_at else None,
        "decision_reason": m.decision_reason,
        "created_at": m.created_at.isoformat() if m.created_at else None,
    }


# --------------------------------------------------------------------------- catalogue


def _add_requirements(
    s: Session, p: Principal, framework: GrcFramework, reqs: list[dict[str, Any]]
) -> list[GrcRequirement]:
    rows: list[GrcRequirement] = []
    seen: set[str] = set()
    for raw in reqs:
        ref = str(raw.get("ref") or raw.get("id") or "").strip()
        title = str(raw.get("title") or "").strip()
        if not ref or not title:
            raise ValidationFailed("every requirement needs a ref and a title")
        if ref in seen:
            raise ValidationFailed(f"duplicate requirement ref '{ref}'")
        seen.add(ref)
        row = GrcRequirement(
            tenant_id=p.tenant_id,
            framework_id=framework.id,
            ref=ref[:80],
            title=title[:300],
            category=(str(raw["category"])[:100] if raw.get("category") else None),
            description=(str(raw["description"]) if raw.get("description") else None),
        )
        s.add(row)
        rows.append(row)
    s.flush()
    return rows


def activate_builtin_framework(
    ctx: PlatformContext,
    p: Principal,
    *,
    pack_key: str,
    evidence_max_age_days: int = 365,
) -> dict[str, Any]:
    _guard(p, "privacy.evidence.manage")
    pack = BUILTIN_PACKS.get(pack_key)
    if pack is None:
        raise ValidationFailed(f"unknown built-in framework '{pack_key}'")
    name, version, reqs = pack
    return _create_framework(
        ctx,
        p,
        key=pack_key,
        name=name,
        version=version,
        source="builtin",
        requirements=[
            {"ref": r["id"], "title": r["title"], "category": r.get("category")} for r in reqs
        ],
        evidence_max_age_days=evidence_max_age_days,
    )


def create_custom_framework(
    ctx: PlatformContext,
    p: Principal,
    *,
    key: str,
    name: str,
    version: str,
    requirements: list[dict[str, Any]],
    evidence_max_age_days: int = 365,
) -> dict[str, Any]:
    _guard(p, "privacy.evidence.manage")
    return _create_framework(
        ctx,
        p,
        key=key,
        name=name,
        version=version,
        source="custom",
        requirements=requirements,
        evidence_max_age_days=evidence_max_age_days,
    )


def _create_framework(
    ctx: PlatformContext,
    p: Principal,
    *,
    key: str,
    name: str,
    version: str,
    source: str,
    requirements: list[dict[str, Any]],
    evidence_max_age_days: int,
) -> dict[str, Any]:
    key, name, version = key.strip().lower(), name.strip(), version.strip()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{1,79}", key):
        raise ValidationFailed("key must be 2-80 lowercase letters, digits, '.', '_' or '-'")
    if not name or not version:
        raise ValidationFailed("name and version are required")
    if not 1 <= len(requirements) <= MAX_REQUIREMENTS:
        raise ValidationFailed(f"a framework needs 1 to {MAX_REQUIREMENTS} requirements")
    if not 1 <= evidence_max_age_days <= 3650:
        raise ValidationFailed("evidence_max_age_days must be between 1 and 3650")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        exists = s.scalar(
            select(GrcFramework.id).where(
                GrcFramework.tenant_id == p.tenant_id,
                GrcFramework.key == key,
                GrcFramework.version == version,
            )
        )
        if exists is not None:
            raise Conflict(f"framework '{key}' version '{version}' already exists")
        fw = GrcFramework(
            tenant_id=p.tenant_id,
            key=key,
            name=name[:200],
            version=version[:40],
            source=source,
            status="active",
            evidence_max_age_days=evidence_max_age_days,
            created_by=p.user_id,
            created_at=_now(),
            updated_at=_now(),
        )
        s.add(fw)
        try:
            s.flush()
        except IntegrityError as exc:
            raise Conflict("framework already exists") from exc
        rows = _add_requirements(s, p, fw, requirements)
        _audit(
            s,
            p,
            "grc.framework.created",
            "grc_framework",
            fw.id,
            {"key": key, "version": version, "requirements": len(rows)},
        )
        return _framework_view(fw, len(rows))


def retire_framework(ctx: PlatformContext, p: Principal, framework_id: uuid.UUID) -> dict[str, Any]:
    _guard(p, "privacy.evidence.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        fw = _framework(s, p, framework_id)
        if fw.status == "retired":
            raise Conflict("framework is already retired")
        fw.status = "retired"
        fw.updated_at = _now()
        _audit(s, p, "grc.framework.retired", "grc_framework", fw.id, {"key": fw.key})
        return _framework_view(fw)


def _framework(s: Session, p: Principal, framework_id: uuid.UUID) -> GrcFramework:
    fw = s.scalar(
        select(GrcFramework).where(
            GrcFramework.id == framework_id, GrcFramework.tenant_id == p.tenant_id
        )
    )
    if fw is None:
        raise NotFound("framework not found")
    return fw


def list_frameworks(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    _guard(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        fws = list(
            s.scalars(
                select(GrcFramework)
                .where(GrcFramework.tenant_id == p.tenant_id)
                .order_by(GrcFramework.key, GrcFramework.version.desc())
            )
        )
        out = []
        for f in fws:
            n = len(
                list(
                    s.scalars(select(GrcRequirement.id).where(GrcRequirement.framework_id == f.id))
                )
            )
            out.append(_framework_view(f, n))
        return out


def get_framework(ctx: PlatformContext, p: Principal, framework_id: uuid.UUID) -> dict[str, Any]:
    _guard(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        fw = _framework(s, p, framework_id)
        reqs = list(
            s.scalars(
                select(GrcRequirement)
                .where(GrcRequirement.framework_id == fw.id)
                .order_by(GrcRequirement.ref)
            )
        )
        out = _framework_view(fw, len(reqs))
        out["requirements"] = [_requirement_view(r) for r in reqs]
        return out


# --------------------------------------------------------------------------- mappings


def _tokens(*parts: str | None) -> set[str]:
    words = re.findall(r"[a-z0-9]{4,}", " ".join(x for x in parts if x).lower())
    return {w for w in words if w not in _STOP}


def _score(control: ComplianceControl, req: GrcRequirement) -> tuple[float, str] | None:
    if control.control_code.strip().lower() == req.ref.strip().lower():
        return 0.9, f"control code '{control.control_code}' equals requirement ref '{req.ref}'"
    a = _tokens(control.title, control.description)
    b = _tokens(req.title, req.category, req.description)
    shared = a & b
    if not shared or not a or not b:
        return None
    score = len(shared) / len(a | b)
    if score < MIN_CONFIDENCE:
        return None
    terms = ", ".join(sorted(shared)[:6])
    return round(min(score, 0.85), 2), f"shared terms: {terms}"


def suggest_mappings(ctx: PlatformContext, p: Principal, framework_id: uuid.UUID) -> dict[str, Any]:
    """Create *unverified* suggestions. Never approves anything and never counts as coverage."""
    _guard(p, "privacy.evidence.manage")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        fw = _framework(s, p, framework_id)
        if fw.status != "active":
            raise Conflict("framework is retired")
        reqs = list(s.scalars(select(GrcRequirement).where(GrcRequirement.framework_id == fw.id)))
        controls = list(
            s.scalars(select(ComplianceControl).where(ComplianceControl.tenant_id == p.tenant_id))
        )
        existing = {
            (m.control_id, m.requirement_id)
            for m in s.scalars(
                select(GrcControlMapping).where(
                    GrcControlMapping.requirement_id.in_([r.id for r in reqs])
                )
            )
        }
        created: list[GrcControlMapping] = []
        for r in reqs:
            scored = []
            for c in controls:
                if (c.id, r.id) in existing:
                    continue
                res = _score(c, r)
                if res:
                    scored.append((res[0], res[1], c))
            scored.sort(key=lambda x: (-x[0], x[2].control_code))
            for conf, why, c in scored[:MAX_SUGGESTIONS_PER_REQUIREMENT]:
                row = GrcControlMapping(
                    tenant_id=p.tenant_id,
                    control_id=c.id,
                    requirement_id=r.id,
                    status="suggested",
                    origin="ai",
                    method=SUGGEST_METHOD,
                    confidence=conf,
                    rationale=why[:1000],
                    created_by=p.user_id,
                    created_at=_now(),
                )
                s.add(row)
                created.append(row)
        s.flush()
        _audit(
            s,
            p,
            "grc.mapping.suggested",
            "grc_framework",
            fw.id,
            {"count": len(created), "method": SUGGEST_METHOD},
        )
        return {
            "framework_id": str(fw.id),
            "method": SUGGEST_METHOD,
            "created": len(created),
            "suggestion_ids": [str(m.id) for m in created],
            "note": "Suggestions are unverified and do not count as coverage until approved.",
        }


def create_mapping(
    ctx: PlatformContext,
    p: Principal,
    *,
    control_id: uuid.UUID,
    requirement_id: uuid.UUID,
    rationale: str,
) -> dict[str, Any]:
    """A human with decision rights maps a control directly; it is approved immediately."""
    _guard(p, "grc.mapping.decide")
    if not rationale.strip():
        raise ValidationFailed("a rationale is required")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        _control_and_requirement(s, p, control_id, requirement_id)
        row = s.scalar(
            select(GrcControlMapping).where(
                GrcControlMapping.control_id == control_id,
                GrcControlMapping.requirement_id == requirement_id,
            )
        )
        now = _now()
        if row is not None and row.status == "approved":
            raise Conflict("mapping already approved")
        if row is None:
            row = GrcControlMapping(
                tenant_id=p.tenant_id,
                control_id=control_id,
                requirement_id=requirement_id,
                origin="human",
                method="manual",
                created_by=p.user_id,
                created_at=now,
                rationale="",
                status="approved",
            )
            s.add(row)
        row.status = "approved"
        row.rationale = rationale.strip()[:1000]
        row.decided_by, row.decided_at, row.decision_reason = p.user_id, now, None
        s.flush()
        _audit(s, p, "grc.mapping.approved", "grc_control_mapping", row.id, {"origin": "human"})
        return _mapping_view(row)


def _control_and_requirement(
    s: Session, p: Principal, control_id: uuid.UUID, requirement_id: uuid.UUID
) -> None:
    c = s.scalar(
        select(ComplianceControl.id).where(
            ComplianceControl.id == control_id, ComplianceControl.tenant_id == p.tenant_id
        )
    )
    r = s.scalar(
        select(GrcRequirement.id).where(
            GrcRequirement.id == requirement_id, GrcRequirement.tenant_id == p.tenant_id
        )
    )
    if c is None or r is None:
        raise NotFound("control or requirement not found")


def decide_mapping(
    ctx: PlatformContext,
    p: Principal,
    mapping_id: uuid.UUID,
    *,
    decision: str,
    reason: str | None,
) -> dict[str, Any]:
    _guard(p, "grc.mapping.decide")  # human-only
    if decision not in ("approved", "rejected"):
        raise ValidationFailed("decision must be approved or rejected")
    if decision == "rejected" and not (reason and reason.strip()):
        raise ValidationFailed("a reason is required to reject a mapping")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        row = s.scalar(
            select(GrcControlMapping)
            .where(GrcControlMapping.id == mapping_id, GrcControlMapping.tenant_id == p.tenant_id)
            .with_for_update()
        )
        if row is None:
            raise NotFound("mapping not found")
        if row.status != "suggested":
            raise Conflict(f"mapping is already {row.status}")
        row.status = decision
        row.decided_by, row.decided_at = p.user_id, _now()
        row.decision_reason = reason.strip()[:1000] if reason else None
        _audit(
            s,
            p,
            f"grc.mapping.{decision}",
            "grc_control_mapping",
            row.id,
            {"origin": row.origin, "method": row.method},
        )
        return _mapping_view(row)


def list_mappings(
    ctx: PlatformContext,
    p: Principal,
    *,
    framework_id: uuid.UUID | None = None,
    status: str | None = None,
) -> list[dict[str, Any]]:
    _guard(p, "privacy.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        stmt = select(GrcControlMapping).where(GrcControlMapping.tenant_id == p.tenant_id)
        if framework_id is not None:
            ids = select(GrcRequirement.id).where(GrcRequirement.framework_id == framework_id)
            stmt = stmt.where(GrcControlMapping.requirement_id.in_(ids))
        if status:
            stmt = stmt.where(GrcControlMapping.status == status)
        rows = s.scalars(stmt.order_by(GrcControlMapping.created_at.desc()).limit(500))
        return [_mapping_view(m) for m in rows]


# --------------------------------------------------------------------------- coverage


def classify_evidence(ev: EvidenceItem, *, max_age_days: int, today: date) -> str:
    """verified evidence is current, stale (older than policy) or expired (past valid_until)."""
    if ev.status != "verified":
        return "unverified"
    if ev.valid_until is not None and ev.valid_until < today:
        return "expired"
    if ev.verified_at is not None and ev.verified_at.date() < today - timedelta(days=max_age_days):
        return "stale"
    return "current"


def coverage(
    ctx: PlatformContext, p: Principal, framework_id: uuid.UUID, *, today: date | None = None
) -> dict[str, Any]:
    _guard(p, "privacy.read")
    today = today or _now().date()
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        fw = _framework(s, p, framework_id)
        reqs = list(
            s.scalars(
                select(GrcRequirement)
                .where(GrcRequirement.framework_id == fw.id)
                .order_by(GrcRequirement.ref)
            )
        )
        maps = list(
            s.scalars(
                select(GrcControlMapping).where(
                    GrcControlMapping.requirement_id.in_([r.id for r in reqs])
                )
            )
        )
        control_ids = {m.control_id for m in maps if m.status == "approved"}
        evidence_by_control: dict[uuid.UUID, list[EvidenceItem]] = {}
        if control_ids:
            for ev in s.scalars(
                select(EvidenceItem).where(
                    EvidenceItem.tenant_id == p.tenant_id, EvidenceItem.control_id.in_(control_ids)
                )
            ):
                if ev.control_id is not None:
                    evidence_by_control.setdefault(ev.control_id, []).append(ev)

        rows: list[dict[str, Any]] = []
        counts = {"covered": 0, "stale": 0, "no_evidence": 0, "unmapped": 0}
        for r in reqs:
            mine = [m for m in maps if m.requirement_id == r.id]
            approved = [m for m in mine if m.status == "approved"]
            pending = sum(1 for m in mine if m.status == "suggested")
            kinds: list[str] = []
            for m in approved:
                for ev in evidence_by_control.get(m.control_id, []):
                    kinds.append(
                        classify_evidence(ev, max_age_days=fw.evidence_max_age_days, today=today)
                    )
            if not approved:
                state = "unmapped"
            elif "current" in kinds:
                state = "covered"
            elif "stale" in kinds or "expired" in kinds:
                state = "stale"
            else:
                state = "no_evidence"
            counts[state] += 1
            rows.append(
                {
                    **_requirement_view(r),
                    "state": state,
                    "approved_controls": [str(m.control_id) for m in approved],
                    "pending_suggestions": pending,
                    "evidence": {k: kinds.count(k) for k in sorted(set(kinds))},
                }
            )
        total = len(reqs)
        return {
            "framework": _framework_view(fw, total),
            "as_of": today.isoformat(),
            "summary": {
                **counts,
                "total": total,
                "covered_pct": round(100 * counts["covered"] / total, 1) if total else 0.0,
            },
            "requirements": rows,
        }
