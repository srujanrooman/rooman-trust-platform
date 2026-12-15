"""Shared RLS-safe legal-hold query helper for retention and purge workflows."""

from __future__ import annotations

import uuid

from sqlalchemy import text
from sqlalchemy.orm import Session

from trust.shared.privacy_ports import canonical_privacy_lock_key


def acquire_privacy_advisory_lock(session: Session, tenant_id: uuid.UUID) -> None:
    """Acquire the canonical tenant-scoped advisory transaction lock before hold/retention ops."""
    session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:lock_key))"),
        {"lock_key": canonical_privacy_lock_key(tenant_id)},
    )


def list_active_legal_holds(
    session: Session, scope_module: str
) -> tuple[bool, set[uuid.UUID], set[str]]:
    """Return (has_global_hold, held_subject_ids, held_subject_refs) within the active tenant session."""
    rows = session.execute(
        text(
            "SELECT scope_subject_id, scope_subject_ref "
            "FROM legal_hold "
            "WHERE status = 'active' AND scope_module IN ('all', :scope_module)"
        ),
        {"scope_module": scope_module},
    ).all()

    global_hold = any(r[0] is None and r[1] is None for r in rows)
    held_ids: set[uuid.UUID] = set()
    for r in rows:
        if r[0] is not None:
            held_ids.add(r[0] if isinstance(r[0], uuid.UUID) else uuid.UUID(str(r[0])))
    held_refs = {str(r[1]) for r in rows if r[1]}
    return global_hold, held_ids, held_refs
