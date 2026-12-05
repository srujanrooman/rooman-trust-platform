"""Module-local domain errors for Privacy & Compliance."""

from __future__ import annotations

from trust.shared.errors import Conflict, DomainError, ValidationFailed


class OwnerAdapterNotConfigured(DomainError):
    status = 501
    code = "OWNER_ADAPTER_NOT_CONFIGURED"
    title = "Owner module adapter is not configured"


class ServiceUnavailable(DomainError):
    status = 503
    code = "SERVICE_UNAVAILABLE"
    title = "Privacy dependency service unavailable"


class RetentionAnchorUnavailable(ValidationFailed):
    code = "RETENTION_ANCHOR_UNAVAILABLE"
    title = "Retention anchor timestamp is unavailable"


class RetentionRuleEffectiveWindowConflict(Conflict):
    code = "RETENTION_RULE_EFFECTIVE_WINDOW_CONFLICT"
    title = "Retention rule effective window conflict"
