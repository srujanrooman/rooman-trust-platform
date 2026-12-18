"""Central authorization decision (deny by default).

Every protected endpoint calls `authorize` (usually via `require_permission`). Business
modules later pass a ResourceContext so resource-level rules (tenant match, external-vendor
scope) are enforced in one place rather than re-implemented per module.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from trust.shared.errors import Forbidden


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    tenant_id: uuid.UUID
    session_id: uuid.UUID
    membership_id: uuid.UUID
    kind: str  # "human" | "service" | "ai"
    user_kind: str  # "internal" | "external"
    vendor_id: uuid.UUID | None
    permissions: frozenset[str]
    is_platform_admin: bool
    correlation_id: str


@dataclass(frozen=True)
class ResourceContext:
    tenant_id: uuid.UUID
    vendor_id: uuid.UUID | None = None  # set for vendor-scoped resources


# Permissions that must never be exercised by a non-human principal (Step 11 SEC rules).
HUMAN_ONLY = frozenset(
    {
        "contract.approve",
        "contract.send_for_signature",
        "vault.item.reveal",
        "ai.result.review",
        "ai.plan.decide",
        "grc.mapping.decide",
        "link.verify",
        "privacy.decision.sign",
        "role.assign",
        "vendor.approve",
        "user.manage",
    }
)


def authorize(
    principal: Principal, permission: str, resource: ResourceContext | None = None
) -> None:
    if permission in HUMAN_ONLY and principal.kind != "human":
        raise Forbidden("this action requires a human principal")
    if permission not in principal.permissions:
        raise Forbidden("missing permission", required=permission)
    if resource is not None:
        if resource.tenant_id != principal.tenant_id:
            # Indistinguishable from "does not exist" to callers; see NotFound handling.
            raise Forbidden("resource belongs to a different tenant")
        if principal.user_kind == "external" and resource.vendor_id != principal.vendor_id:
            raise Forbidden("external user may only access their own vendor record")


def can_grant(actor_permissions: frozenset[str], role_permissions: frozenset[str]) -> bool:
    """Privilege-escalation rule: an actor may only hand out what they themselves hold."""
    return role_permissions <= actor_permissions
