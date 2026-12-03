"""Advisory contract analysis behind the `ContractAnalyzer` port.

`RuleBasedContractAnalyzer` is a deterministic heuristic (regex/keywords). It is NOT a language
model. Trust AI will sit behind the same port in Step 18. Output is strictly advisory data;
contract text can never trigger transitions or approvals.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Protocol

METHOD = "rule-based-v1"

CLAUSE_PATTERNS: dict[str, tuple[str, ...]] = {
    "confidentiality": ("confidential", "non-disclosure", "proprietary information"),
    "termination": ("termination", "terminate for convenience", "notice of termination"),
    "liability_cap": ("limitation of liability", "aggregate liability", "liability cap"),
    "indemnity": ("indemnify", "indemnification", "hold harmless"),
    "payment_terms": ("payment terms", "net 30", "net 45", "invoice", "fees"),
    "governing_law": ("governing law", "jurisdiction", "arbitration"),
    "data_protection": ("data protection", "personal data", "gdpr", "privacy"),
    "sla": ("service level", "uptime", "response time"),
}

REQUIRED_CLAUSES_BY_TYPE: dict[str, tuple[str, ...]] = {
    "nda": ("confidentiality", "termination", "governing_law"),
    "msa": ("confidentiality", "termination", "liability_cap", "payment_terms", "governing_law"),
    "supplier_agreement": (
        "confidentiality",
        "termination",
        "liability_cap",
        "payment_terms",
        "governing_law",
    ),
    "service_agreement": (
        "confidentiality",
        "termination",
        "liability_cap",
        "sla",
        "governing_law",
    ),
    "dpa": ("confidentiality", "data_protection", "termination", "governing_law"),
    "sow": ("payment_terms", "termination"),
}

_RISKY_TERMS: tuple[tuple[str, str], ...] = (
    ("unlimited liability", "Contains uncapped/unlimited liability phrasing"),
    ("sole discretion without notice", "Allows unilateral termination/action without notice"),
    ("auto-renew", "Includes automatic renewal wording; confirm notice window"),
    ("waives all warranties", "Contains broad warranty waiver"),
)


@dataclass(frozen=True)
class RawContractSuggestion:
    kind: str  # clause_identified | missing_clause | risky_term | needs_manual_review
    clause_type: str | None
    value: str | None
    severity: str  # info | warn
    confidence: float
    evidence: str | None


class ContractAnalyzer(Protocol):
    def analyze(
        self,
        body_text: str | None,
        contract_type: str,
        start_on: date | None,
        end_on: date | None,
        value_amount: Decimal | None,
    ) -> list[RawContractSuggestion]: ...


def _snippet(text: str, idx: int, length: int = 80) -> str:
    start = max(0, idx - 25)
    end = min(len(text), idx + length)
    return " ".join(text[start:end].split())[:200]


class RuleBasedContractAnalyzer:
    def analyze(
        self,
        body_text: str | None,
        contract_type: str,
        start_on: date | None,
        end_on: date | None,
        value_amount: Decimal | None,
    ) -> list[RawContractSuggestion]:
        if not body_text or len(body_text.strip()) < 20:
            return [
                RawContractSuggestion(
                    "needs_manual_review",
                    None,
                    None,
                    "warn",
                    1.0,
                    "contract version lacks sufficient machine-readable text",
                )
            ]
        lower = body_text.lower()
        found_types: set[str] = set()
        out: list[RawContractSuggestion] = []

        for ctype, keywords in CLAUSE_PATTERNS.items():
            for kw in keywords:
                pos = lower.find(kw)
                if pos != -1:
                    found_types.add(ctype)
                    out.append(
                        RawContractSuggestion(
                            "clause_identified",
                            ctype,
                            f"{ctype.replace('_', ' ').title()} clause detected",
                            "info",
                            0.75,
                            _snippet(body_text, pos),
                        )
                    )
                    break

        for req in REQUIRED_CLAUSES_BY_TYPE.get(
            contract_type, ("confidentiality", "termination", "governing_law")
        ):
            if req not in found_types:
                out.append(
                    RawContractSuggestion(
                        "missing_clause",
                        req,
                        f"Missing expected {req.replace('_', ' ')} clause",
                        "warn",
                        0.8,
                        f"Expected for {contract_type} agreements",
                    )
                )

        for phrase, explanation in _RISKY_TERMS:
            m = re.search(re.escape(phrase), lower)
            if m:
                out.append(
                    RawContractSuggestion(
                        "risky_term",
                        None,
                        explanation,
                        "warn",
                        0.75,
                        _snippet(body_text, m.start()),
                    )
                )

        if start_on is not None and end_on is not None and end_on < start_on:
            out.append(
                RawContractSuggestion(
                    "risky_term",
                    None,
                    "Contract end date precedes start date",
                    "warn",
                    0.95,
                    f"{start_on.isoformat()} > {end_on.isoformat()}",
                )
            )
        if value_amount is not None and value_amount <= 0:
            out.append(
                RawContractSuggestion(
                    "risky_term",
                    None,
                    "Non-positive contract value specified",
                    "warn",
                    0.7,
                    f"value={value_amount}",
                )
            )
        return out
