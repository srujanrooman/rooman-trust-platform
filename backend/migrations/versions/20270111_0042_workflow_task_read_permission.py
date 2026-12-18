"""Dedicated workflow.task.read permission (workflow reads no longer need document.read).

Revision ID: 0042
Revises: 0041
Create Date: 2027-01-11

Listing and reading standalone workflow tasks was gated by ``document.read``. Reads now use
``workflow.task.read``. To keep every role's effective access unchanged, the new permission is
granted to every role (global and tenant-custom) that currently holds ``document.read``.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0042"
down_revision = "0041"
branch_labels = None
depends_on = None

PERMISSION = ("workflow.task.read", "Read workflow tasks")


def upgrade() -> None:
    op.execute(
        sa.text(
            "INSERT INTO permission (key, description) VALUES (:k, :d) ON CONFLICT DO NOTHING"
        ).bindparams(k=PERMISSION[0], d=PERMISSION[1])
    )
    op.execute(
        sa.text(
            "INSERT INTO role_permission (role_id, permission_key) "
            "SELECT role_id, :p FROM role_permission WHERE permission_key = 'document.read' "
            "ON CONFLICT DO NOTHING"
        ).bindparams(p=PERMISSION[0])
    )


def downgrade() -> None:
    op.execute(
        sa.text("DELETE FROM role_permission WHERE permission_key = :k").bindparams(k=PERMISSION[0])
    )
    op.execute(sa.text("DELETE FROM permission WHERE key = :k").bindparams(k=PERMISSION[0]))
