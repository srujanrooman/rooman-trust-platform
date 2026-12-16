"""Onboarding requirements, document types and the vendor state machine."""

from __future__ import annotations

# requirement_key -> (label, mandatory). Default checklist for every new vendor; per-tenant
# customisation is not implemented yet (documented gap).
REQUIREMENTS: dict[str, tuple[str, bool]] = {
    "business_registration": ("Business registration certificate", True),
    "tax_registration": ("Tax registration certificate", True),
    "bank_proof": ("Bank account proof (cancelled cheque / bank letter)", True),
    "insurance_certificate": ("Insurance certificate", False),
    "quality_certificate": ("Quality / ISO certificate", False),
}
DOC_TYPES = frozenset(REQUIREMENTS) | {"other"}

# action -> (allowed from-states, resulting state)
TRANSITIONS: dict[str, tuple[frozenset[str], str]] = {
    "submit": (frozenset({"onboarding", "changes_requested"}), "submitted"),
    "submit-internal": (frozenset({"draft", "changes_requested"}), "submitted"),
    "start-review": (frozenset({"submitted"}), "in_review"),
    "request-changes": (frozenset({"in_review"}), "changes_requested"),
    "reject": (frozenset({"in_review"}), "rejected"),
    "approve": (frozenset({"in_review"}), "active"),
    "suspend": (frozenset({"active"}), "suspended"),
    "reinstate": (frozenset({"suspended"}), "active"),
    "archive": (frozenset({"active", "rejected"}), "archived"),
}
ACTION_PERMISSION: dict[str, str] = {
    "submit": "vendor.submit",
    "submit-internal": "vendor.manage",
    "start-review": "vendor.verify",
    "request-changes": "vendor.verify",
    "reject": "vendor.verify",
    "approve": "vendor.approve",
    "suspend": "vendor.approve",
    "reinstate": "vendor.approve",
    "archive": "vendor.approve",
}
REASON_REQUIRED = frozenset({"request-changes", "reject", "suspend"})
VENDOR_EDITABLE_BY_VENDOR = frozenset({"invited", "onboarding", "changes_requested"})
