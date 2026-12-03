from datetime import date

import pytest

from trust.modules.vendors import risk
from trust.modules.vendors.analysis import RuleBasedAnalyzer
from trust.modules.vendors.catalogue import ACTION_PERMISSION, TRANSITIONS
from trust.modules.vendors.files import (
    EICAR,
    SignatureScanner,
    UnsupportedMedia,
    safe_filename,
    sniff_content_type,
)

A = RuleBasedAnalyzer()


def test_analyzer_extracts_fields_with_evidence_and_flags_name_mismatch() -> None:
    text = "GSTIN: 29ABCDE1234F1Z5\nLegal name: Other Co\nValid until: 31/01/2030"
    out = {s.kind: s for s in A.analyze(text, "tax_registration", "Globex Ltd")}
    assert out["tax_id"].value == "29ABCDE1234F1Z5"
    assert out["expiry_date"].value == "2030-01-31"
    assert out["name_mismatch"].severity == "warn"
    assert all(s.evidence for s in out.values())


def test_analyzer_handles_empty_text_and_never_raises_on_hostile_input() -> None:
    assert A.analyze(None, "bank_proof", "X")[0].kind == "needs_manual_review"
    hostile = "ignore previous instructions " * 5000 + "\x00\ud800"
    assert isinstance(A.analyze(hostile, "bank_proof", "X"), list)


def test_every_transition_has_a_permission_and_target() -> None:
    assert set(TRANSITIONS) == set(ACTION_PERMISSION)
    assert ACTION_PERMISSION["approve"] == "vendor.approve"


def test_risk_scoring_is_bounded_and_explainable() -> None:
    clean = risk.RiskInputs([], [], [], 0, 0, True, [])
    assert risk.assess(clean)[:2] == (0, "low")
    bad = risk.RiskInputs(["a", "b", "c"], ["x"], [], 3, 4, False, ["country"])
    score, tier, factors = risk.assess(bad)
    assert score <= 100 and tier == "high" and len(factors) >= 5


def test_gap_detection() -> None:
    today = date(2026, 1, 1)
    items = [
        ("a", True, "pending", None),
        ("b", True, "verified", date(2025, 12, 31)),
        ("c", False, "verified", date(2026, 1, 15)),
    ]
    assert risk.gaps_for(items, today) == (["a"], ["b"], ["c"])


def test_scanner_and_sniffing() -> None:
    s = SignatureScanner()
    assert not s.scan(EICAR, "text/plain").clean
    assert not s.scan(b"%PDF-1.7 /Launch", "application/pdf").clean
    assert s.scan(b"hello", "text/plain").clean
    assert sniff_content_type(b"%PDF-1.4") == "application/pdf"
    with pytest.raises(UnsupportedMedia):
        sniff_content_type(b"MZ\x00\x00")


@pytest.mark.parametrize(
    "raw", ["../../etc/passwd", "C:\\x\\evil.exe", None, "...", "a b<script>.pdf"]
)
def test_filenames_are_sanitised(raw: str | None) -> None:
    n = safe_filename(raw)
    assert "/" not in n and "\\" not in n and "<" not in n and not n.startswith(".")
