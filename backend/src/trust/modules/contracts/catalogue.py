"""Contract types, status catalogue, state machine and approval rules."""

from __future__ import annotations

from decimal import Decimal

CONTRACT_TYPES = frozenset(
    {"msa", "nda", "sow", "dpa", "supplier_agreement", "service_agreement", "other"}
)

RELATIONSHIP_KINDS = frozenset({"original", "amendment", "renewal", "extension"})

EDITABLE_STATUSES = frozenset({"draft", "in_review", "changes_requested"})

# Statuses in which the working draft (text, redlines, custom fields, negotiation rounds) may still
# change: the editable set plus a renewal in progress. Everything else is frozen for tampering.
MUTABLE_STATUSES = EDITABLE_STATUSES | frozenset({"renewing"})

# Statuses visible to an external vendor user bound to the contract's vendor_id.
# Internal drafts, internal review notes and pending-approval internals stay hidden.
VENDOR_VISIBLE_STATUSES = frozenset(
    {
        "approved",
        "out_for_signature",
        "partially_signed",
        "executed",
        "declined",
        "renewing",
        "terminated",
        "expired",
        "voided",
    }
)

# action -> (allowed from-states, resulting state)
# Note: `approve` and signature callbacks are handled by dedicated stage/webhook flows,
# while `submit-review`, `request-changes`, `submit-approval`, `send-for-signature`,
# `renew`, `terminate`, `expire`, `void`, `archive` are explicit lifecycle transitions.
TRANSITIONS: dict[str, tuple[frozenset[str], str]] = {
    "submit-review": (frozenset({"draft", "changes_requested"}), "in_review"),
    "request-changes": (frozenset({"in_review", "pending_approval"}), "changes_requested"),
    "submit-approval": (frozenset({"in_review"}), "pending_approval"),
    "renew": (frozenset({"executed"}), "renewing"),
    "complete-renewal": (frozenset({"renewing"}), "executed"),
    "extend": (frozenset({"executed", "renewing"}), "executed"),
    "terminate": (frozenset({"executed", "renewing"}), "terminated"),
    "expire": (frozenset({"executed", "renewing"}), "expired"),
    "void": (frozenset({"approved", "out_for_signature", "partially_signed"}), "voided"),
    "archive": (
        frozenset({"terminated", "expired", "voided", "declined"}),
        "archived",
    ),
}

ACTION_PERMISSION: dict[str, str] = {
    "submit-review": "contract.submit",
    "request-changes": "contract.submit",
    "submit-approval": "contract.submit",
    "renew": "contract.edit",
    "complete-renewal": "contract.approve",
    "extend": "contract.edit",
    "terminate": "contract.terminate",
    "expire": "contract.terminate",
    "void": "contract.send_for_signature",
    "archive": "contract.terminate",
}

REASON_REQUIRED = frozenset({"request-changes", "terminate", "void"})

DEFAULT_APPROVAL_STAGES_STANDARD: tuple[tuple[str, str], ...] = (
    ("Commercial & Procurement Review", "procurement_manager"),
)
DEFAULT_APPROVAL_STAGES_HIGH_VALUE: tuple[tuple[str, str], ...] = (
    ("Commercial & Procurement Review", "procurement_manager"),
    ("Executive / Contract Approver Sign-off", "contract_approver"),
)


def default_stages_for_value(
    value_amount: Decimal | None, threshold: Decimal
) -> list[tuple[str, str]]:
    """Select sequential approval stages based on tenant value threshold."""
    if value_amount is not None and value_amount >= threshold:
        return list(DEFAULT_APPROVAL_STAGES_HIGH_VALUE)
    return list(DEFAULT_APPROVAL_STAGES_STANDARD)
