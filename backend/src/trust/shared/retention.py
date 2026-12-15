"""Shared RLS-safe retention rule lookup helper for owner modules."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session


def get_active_retention_rule(
    session: Session,
    rule_id: uuid.UUID,
    *,
    scope_module: str,
    as_of: datetime,
) -> dict[str, Any] | None:
    """Return an active retention rule matching `rule_id` and `scope_module` under RLS."""
    row = (
        session.execute(
            text(
                "SELECT id, rule_key, version, module_scope, data_class, "
                "retention_days, action, effective_from, effective_to "
                "FROM retention_rule "
                "WHERE id = :rule_id "
                "AND status = 'active' "
                "AND module_scope IN ('all', :scope_module) "
                "AND effective_from <= :as_of "
                "AND (effective_to IS NULL OR :as_of < effective_to)"
            ),
            {
                "rule_id": rule_id,
                "scope_module": scope_module,
                "as_of": as_of,
            },
        )
        .mappings()
        .first()
    )
    return dict(row) if row is not None else None
