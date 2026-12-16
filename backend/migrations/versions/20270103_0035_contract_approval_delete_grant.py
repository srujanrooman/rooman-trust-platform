"""Grant DELETE on contract_approval to the runtime role.

``0004_contracts`` granted the app role only SELECT, INSERT and UPDATE on its tables, but
``service._build_approval_stages`` deletes the unapproved stage rows of a version when a contract is
re-submitted for approval. Under the non-owner ``trust_app`` role that raised
``permission denied for table contract_approval``.

Least privilege: only ``contract_approval`` is widened. Row-level security (tenant isolation) still
applies to the new privilege, and the application refuses to delete a version that already has an
approved stage. Historical migration 0004 is deliberately left untouched.

Revision ID: 0035
Revises: 0034
Create Date: 2026-12-29 09:00:00.000000
"""

from __future__ import annotations

from alembic import op

revision = "0035"
down_revision = "0034"
branch_labels = None
depends_on = None

APP_ROLE = "trust_app"


def upgrade() -> None:
    op.execute(f"GRANT DELETE ON contract_approval TO {APP_ROLE}")


def downgrade() -> None:
    op.execute(f"REVOKE DELETE ON contract_approval FROM {APP_ROLE}")
