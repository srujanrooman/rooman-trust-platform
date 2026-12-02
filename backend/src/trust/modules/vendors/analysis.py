"""Document analysis behind the `DocumentAnalyzer` port.

`RuleBasedAnalyzer` is a deterministic heuristic (regex/keywords). It is NOT a language model
and must not be described as one. A model-backed analyzer will implement the same port in
Step 18, routed through the Trust AI gateway and the tenant's routing policy.

Safety properties (tested): output is data only; document text is never interpreted as
instructions; nothing here can change vendor state — suggestions need human review.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Protocol

METHOD = "rule-based-v1"

_KEYWORDS: dict[str, tuple[str, ...]] = {
    "business_registration": (
        "certificate of incorporation",
        "registration",
        "registrar of companies",
    ),
    "tax_registration": (
        "gstin",
        "tax registration",
        "vat registration",
        "tax identification",
        "pan",
    ),
    "bank_proof": ("bank", "account number", "ifsc", "iban", "cancelled cheque"),
    "insurance_certificate": ("insurance", "policy number", "insured"),
    "quality_certificate": ("iso 9001", "iso 27001", "quality management"),
}
_TAX_ID = re.compile(
    r"(?:gstin|pan|tin|vat|ein|tax\s*id(?:entification)?(?:\s*number)?)\s*[:#-]?\s*([A-Z0-9][A-Z0-9-]{7,19})",
    re.IGNORECASE,
)
_EXPIRY = re.compile(
    r"(?:valid\s+(?:until|till|through|upto)|expir(?:y|es|ation)(?:\s+date)?|valid\s+to)"
    r"\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})",
    re.IGNORECASE,
)
_NAME = re.compile(
    r"(?:legal\s+name|name\s+of\s+(?:the\s+)?(?:company|firm|entity)|registered\s+name)"
    r"\s*[:\-]\s*([^\n\r]{3,120})",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RawSuggestion:
    kind: str  # tax_id | expiry_date | legal_name | name_mismatch | doc_type_mismatch | needs_manual_review
    value: str | None
    severity: str  # info | warn
    confidence: float
    evidence: str | None


class DocumentAnalyzer(Protocol):
    def analyze(
        self, text: str | None, doc_type: str, vendor_legal_name: str
    ) -> list[RawSuggestion]: ...


def _snippet(text: str, start: int, end: int) -> str:
    return " ".join(text[max(0, start - 20) : end + 20].split())[:200]


def _parse_date(raw: str) -> date | None:
    try:
        if "-" in raw and raw[:4].isdigit() and len(raw) == 10 and raw[4] == "-":
            return date.fromisoformat(raw)
        d, m, y = (int(p) for p in re.split(r"[/-]", raw))
        return date(y, m, d)
    except ValueError:
        return None


def _norm(name: str) -> str:
    return re.sub(
        r"[^a-z0-9]", "", name.lower().replace("pvt", "private").replace("ltd", "limited")
    )


class RuleBasedAnalyzer:
    def analyze(
        self, text: str | None, doc_type: str, vendor_legal_name: str
    ) -> list[RawSuggestion]:
        if not text or not text.strip():
            return [
                RawSuggestion(
                    "needs_manual_review", None, "warn", 1.0, "no machine-readable text found"
                )
            ]
        out: list[RawSuggestion] = []
        if m := _TAX_ID.search(text):
            out.append(
                RawSuggestion("tax_id", m.group(1).upper(), "info", 0.7, _snippet(text, *m.span()))
            )
        if m := _EXPIRY.search(text):
            d = _parse_date(m.group(1))
            if d is not None:
                out.append(
                    RawSuggestion(
                        "expiry_date", d.isoformat(), "info", 0.8, _snippet(text, *m.span())
                    )
                )
        if m := _NAME.search(text):
            found = m.group(1).strip()
            out.append(RawSuggestion("legal_name", found, "info", 0.7, _snippet(text, *m.span())))
            if _norm(found) != _norm(vendor_legal_name) and _norm(vendor_legal_name) not in _norm(
                found
            ):
                out.append(
                    RawSuggestion(
                        "name_mismatch",
                        found,
                        "warn",
                        0.75,
                        f"document name differs from vendor profile ({vendor_legal_name})",
                    )
                )
        lower = text.lower()
        if doc_type in _KEYWORDS and not any(k in lower for k in _KEYWORDS[doc_type]):
            others = [
                t for t, ks in _KEYWORDS.items() if t != doc_type and any(k in lower for k in ks)
            ]
            out.append(
                RawSuggestion(
                    "doc_type_mismatch",
                    others[0] if others else None,
                    "warn",
                    0.5,
                    f"content does not look like a {doc_type.replace('_', ' ')}",
                )
            )
        return out
