"""Five-factor AI routing policy evaluator and defense-in-depth redactor."""

from __future__ import annotations

import re
from dataclasses import dataclass

from trust.shared.settings import Settings


@dataclass(frozen=True)
class RoutingInput:
    tenant_routing_policy: str  # "private_only" | "cloud_allowed"
    data_classification: str  # "public" | "internal" | "confidential" | "restricted"
    task_allow_cloud: bool
    cloud_zdr_approved: bool


@dataclass(frozen=True)
class RoutingDecision:
    tier: str  # "private" | "cloud"
    effective_policy: str  # "private_only" | "cloud_allowed"
    reason: str


def evaluate_routing_policy(settings: Settings, inp: RoutingInput) -> RoutingDecision:
    """Five-factor routing decision: most restrictive applicable policy always wins."""
    if not settings.ai_allow_cloud_providers:
        return RoutingDecision("private", "private_only", "platform_policy_disallows_cloud")
    if inp.tenant_routing_policy != "cloud_allowed":
        return RoutingDecision("private", "private_only", "tenant_policy_private_only")
    if inp.data_classification == "restricted":
        return RoutingDecision("private", "private_only", "restricted_data_classification")
    if not inp.task_allow_cloud:
        return RoutingDecision("private", "private_only", "task_requires_private_runtime")
    if not (
        settings.ai_cloud_zdr_approved
        and inp.cloud_zdr_approved
        and settings.ai_cloud_provider != "none"
    ):
        return RoutingDecision("private", "private_only", "cloud_provider_not_zdr_approved")
    return RoutingDecision("cloud", "cloud_allowed", "all_five_factors_permit_approved_cloud")


# Defense-in-depth minimization patterns only; NEVER treated as a guarantee of complete PII/secret removal.
_REDACTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("BANK_ACCOUNT", re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{11,30}\b")),
    ("IFSC", re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")),
    ("BEARER_OR_KEY", re.compile(r"(?:sk-[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9._-]{16,})")),
    ("PEM_BLOCK", re.compile(r"-----BEGIN [A-Z ]+-----[\s\S]*?-----END [A-Z ]+-----")),
    ("TAX_OR_GOV_ID", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
)


@dataclass(frozen=True)
class RedactionResult:
    text: str
    counts: dict[str, int]


def redact_for_cloud(text: str) -> RedactionResult:
    """Best-effort minimization before cloud egress. Not a guarantee against sensitive leakage."""
    out = text
    counts: dict[str, int] = {}
    for label, pattern in _REDACTION_PATTERNS:
        out, n = pattern.subn(f"[REDACTED:{label}]", out)
        if n > 0:
            counts[label] = n
    return RedactionResult(text=out, counts=counts)
