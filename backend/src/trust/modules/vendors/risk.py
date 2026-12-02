"""Advisory vendor risk scoring (deterministic, explainable). A human sets the final tier."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

METHOD = "rule-based-v1"


@dataclass(frozen=True)
class RiskInputs:
    missing_mandatory: list[str]
    expired: list[str]
    expiring_soon: list[str]
    rejected_documents: int
    open_warnings: int  # pending/accepted warn-level AI suggestions
    tax_id_present: bool
    profile_missing: list[str]


def gaps_for(
    items: list[tuple[str, bool, str, date | None]], today: date
) -> tuple[list[str], list[str], list[str]]:
    """items: (requirement_key, mandatory, status, expires_on) -> (missing, expired, soon)."""
    missing = [k for k, mand, st, _ in items if mand and st in ("pending", "rejected")]
    expired = [k for k, _, st, exp in items if exp and exp < today and st != "waived"]
    soon = [
        k
        for k, _, st, exp in items
        if exp and today <= exp <= today + timedelta(days=30) and st != "waived"
    ]
    return missing, expired, soon


def assess(r: RiskInputs) -> tuple[int, str, list[dict[str, Any]]]:
    factors: list[dict[str, Any]] = []

    def add(key: str, points: int, detail: str) -> None:
        factors.append({"factor": key, "points": points, "detail": detail})

    if r.missing_mandatory:
        add(
            "missing_mandatory_documents",
            min(40, 15 * len(r.missing_mandatory)),
            ", ".join(r.missing_mandatory),
        )
    if r.expired:
        add("expired_documents", min(30, 20 * len(r.expired)), ", ".join(r.expired))
    if r.expiring_soon:
        add("documents_expiring_soon", 5, ", ".join(r.expiring_soon))
    if r.rejected_documents:
        add(
            "rejected_uploads",
            min(15, 5 * r.rejected_documents),
            f"{r.rejected_documents} upload(s) failed checks",
        )
    if r.open_warnings:
        add(
            "unresolved_document_warnings",
            min(20, 10 * r.open_warnings),
            f"{r.open_warnings} warning(s)",
        )
    if not r.tax_id_present:
        add("tax_id_not_confirmed", 10, "no confirmed tax identifier")
    if r.profile_missing:
        add("incomplete_profile", 10, ", ".join(r.profile_missing))
    score = min(100, sum(f["points"] for f in factors))
    tier = "low" if score < 25 else "medium" if score < 55 else "high"
    return score, tier, factors
