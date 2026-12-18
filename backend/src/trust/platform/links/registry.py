"""Static registry of linkable entity types and link relations.

Modules are forbidden to import each other, so the link layer cannot import their models.
Instead each linkable type is declared here with its table and the permission needed to *see*
it. Table names come only from this literal registry, never from request input.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EntityType:
    key: str
    table: str
    read_permission: str
    label: str


ENTITY_TYPES: dict[str, EntityType] = {
    t.key: t
    for t in (
        EntityType("vendor", "vendor", "vendor.read", "Vendor"),
        EntityType("contract", "contract", "contract.read", "Contract"),
        EntityType("processing_record", "processing_record", "privacy.read", "Processing record"),
        EntityType("privacy_request", "privacy_request", "privacy.read", "Privacy request"),
        EntityType("compliance_control", "compliance_control", "privacy.read", "Control"),
        EntityType("evidence_item", "evidence_item", "privacy.read", "Evidence item"),
        EntityType("library_document", "library_document", "document.read", "Document"),
        EntityType("vault_item", "vault_item", "vault.item.read_meta", "Vault item"),
        EntityType("form", "form", "form.read", "Form"),
        EntityType("form_submission", "form_submission", "form.read", "Form submission"),
    )
}

# relation key -> (label, symmetric). A symmetric relation has no direction, so the pair is
# stored in a canonical order and a reversed duplicate is rejected.
RELATIONS: dict[str, tuple[str, bool]] = {
    "relates_to": ("Relates to", True),
    "governs": ("Governs", False),
    "evidences": ("Evidences", False),
    "depends_on": ("Depends on", False),
    "derived_from": ("Derived from", False),
    "supersedes": ("Supersedes", False),
}
