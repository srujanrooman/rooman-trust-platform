"""workflow.task.read must preserve every role's effective access to workflow tasks."""

from __future__ import annotations

from trust.platform.authorization.catalogue import PERMISSIONS, ROLES


def test_workflow_task_read_is_defined() -> None:
    assert "workflow.task.read" in PERMISSIONS


def test_workflow_task_read_is_held_exactly_by_roles_that_held_document_read() -> None:
    # Reads used to need document.read; migration 0042 grants the new permission to the same
    # holders so nobody gains or loses access. Roles that complete tasks but never read
    # documents (external_vendor) stay unable to list tasks, as before.
    for key, (_label, perms) in ROLES.items():
        assert ("workflow.task.read" in perms) == ("document.read" in perms), key
