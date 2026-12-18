"""Workflow task API integration tests with real PostgreSQL RLS."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from tests.integration.conftest import Api

pytestmark = pytest.mark.integration


def _create_task(api: Api, headers: dict[str, str], title: str = "Review contract") -> str:
    r = api.client.post(
        "/api/v1/workflow/tasks",
        headers=headers,
        json={"title": title, "description": "Please review before Friday"},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_workflow_create_list_get_task(api: Api) -> None:
    owner = api.signup("Workflow Owner")
    headers = owner.auth

    task_id = _create_task(api, headers, "Review vendor contract")

    # List tasks
    r = api.client.get("/api/v1/workflow/tasks", headers=headers)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == task_id
    assert items[0]["title"] == "Review vendor contract"
    assert items[0]["status"] == "pending"
    assert items[0]["assignee_id"] is None
    assert items[0]["is_overdue"] is False

    # Get single task
    r = api.client.get(f"/api/v1/workflow/tasks/{task_id}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["id"] == task_id


def test_workflow_cross_tenant_isolation(api: Api) -> None:
    owner_a = api.signup("Workflow Tenant A")
    owner_b = api.signup("Workflow Tenant B")
    headers_a = owner_a.auth
    headers_b = owner_b.auth

    task_a_id = _create_task(api, headers_a, "Task A")
    _create_task(api, headers_b, "Task B")

    # Tenant A should only see their own task
    r = api.client.get("/api/v1/workflow/tasks", headers=headers_a)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == task_a_id

    # Tenant B cannot access Tenant A's task
    r = api.client.get(f"/api/v1/workflow/tasks/{task_a_id}", headers=headers_b)
    assert r.status_code == 404, r.text


def test_workflow_assign_and_complete(api: Api) -> None:
    owner = api.signup("Workflow Assign Owner")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth

    task_id = _create_task(api, headers_owner, "Assignable task")

    # Owner assigns to member
    r = api.client.patch(
        f"/api/v1/workflow/tasks/{task_id}/assign",
        headers=headers_owner,
        json={"assignee_id": member.user_id},
    )
    assert r.status_code == 200, r.text
    assert r.json()["assignee_id"] == member.user_id
    assert r.json()["status"] == "in_progress"

    # Member completes the task
    r = api.client.post(
        f"/api/v1/workflow/tasks/{task_id}/complete",
        headers=headers_member,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "completed"
    assert r.json()["completed_by"] == member.user_id


def test_workflow_complete_unassigned_task_rejected(api: Api) -> None:
    owner = api.signup("Workflow Unassigned Owner")
    headers = owner.auth

    task_id = _create_task(api, headers, "Unassigned task")

    # Cannot complete an unassigned task
    r = api.client.post(
        f"/api/v1/workflow/tasks/{task_id}/complete",
        headers=headers,
    )
    assert r.status_code == 403, r.text


def test_workflow_reject_task(api: Api) -> None:
    owner = api.signup("Workflow Reject Owner")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth

    task_id = _create_task(api, headers_owner, "Rejectable task")

    # Assign to member
    r = api.client.patch(
        f"/api/v1/workflow/tasks/{task_id}/assign",
        headers=headers_owner,
        json={"assignee_id": member.user_id},
    )
    assert r.status_code == 200, r.text

    # Member rejects the task
    r = api.client.post(
        f"/api/v1/workflow/tasks/{task_id}/reject",
        headers=headers_member,
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"


def test_workflow_overdue_tasks(api: Api) -> None:
    owner = api.signup("Workflow Overdue Owner")
    headers = owner.auth

    # Create a task with a due date in the past
    past = datetime.now(UTC) - timedelta(days=1)
    r = api.client.post(
        "/api/v1/workflow/tasks",
        headers=headers,
        json={
            "title": "Overdue task",
            "description": "This was due yesterday",
            "due_at": past.isoformat(),
        },
    )
    assert r.status_code == 201, r.text

    # Create a task with a due date in the future
    future = datetime.now(UTC) + timedelta(days=7)
    r = api.client.post(
        "/api/v1/workflow/tasks",
        headers=headers,
        json={
            "title": "Future task",
            "due_at": future.isoformat(),
        },
    )
    assert r.status_code == 201, r.text

    # Check overdue endpoint
    r = api.client.get("/api/v1/workflow/tasks/overdue", headers=headers)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["title"] == "Overdue task"
    assert items[0]["is_overdue"] is True


def test_workflow_cannot_complete_already_completed(api: Api) -> None:
    owner = api.signup("Workflow Double Complete Owner")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth

    task_id = _create_task(api, headers_owner, "Task to complete once")

    # Assign and complete
    api.client.patch(
        f"/api/v1/workflow/tasks/{task_id}/assign",
        headers=headers_owner,
        json={"assignee_id": member.user_id},
    )
    r = api.client.post(
        f"/api/v1/workflow/tasks/{task_id}/complete",
        headers=headers_member,
    )
    assert r.status_code == 200, r.text

    # Cannot complete again
    r = api.client.post(
        f"/api/v1/workflow/tasks/{task_id}/complete",
        headers=headers_member,
    )
    assert r.status_code == 409, r.text


def test_workflow_cross_user_access_denied(api: Api) -> None:
    owner_a = api.signup("Workflow Cross User A")
    owner_b = api.signup("Workflow Cross User B")
    headers_a = owner_a.auth
    headers_b = owner_b.auth

    task_id = _create_task(api, headers_a, "Private task")

    # Tenant B cannot access Tenant A's task
    r = api.client.get(f"/api/v1/workflow/tasks/{task_id}", headers=headers_b)
    assert r.status_code == 404, r.text

    r = api.client.post(
        f"/api/v1/workflow/tasks/{task_id}/complete",
        headers=headers_b,
    )
    assert r.status_code == 404, r.text


def test_workflow_task_not_found(api: Api) -> None:
    owner = api.signup("Workflow Not Found Owner")
    headers = owner.auth

    fake_id = uuid.uuid4()
    r = api.client.get(f"/api/v1/workflow/tasks/{fake_id}", headers=headers)
    assert r.status_code == 404, r.text


def test_workflow_list_with_status_filter(api: Api) -> None:
    owner = api.signup("Workflow Filter Owner")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth

    # Create two tasks
    task1_id = _create_task(api, headers_owner, "Pending task 1")
    task2_id = _create_task(api, headers_owner, "Pending task 2")

    # Assign and complete task2
    api.client.patch(
        f"/api/v1/workflow/tasks/{task2_id}/assign",
        headers=headers_owner,
        json={"assignee_id": member.user_id},
    )
    api.client.post(
        f"/api/v1/workflow/tasks/{task2_id}/complete",
        headers=headers_member,
    )

    # Filter by pending status
    r = api.client.get("/api/v1/workflow/tasks?status=pending", headers=headers_owner)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == task1_id

    # Filter by completed status
    r = api.client.get("/api/v1/workflow/tasks?status=completed", headers=headers_owner)
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert len(items) == 1
    assert items[0]["id"] == task2_id


def test_workflow_create_requires_non_empty_title(api: Api) -> None:
    owner = api.signup("Workflow Empty Title Owner")
    headers = owner.auth

    r = api.client.post(
        "/api/v1/workflow/tasks",
        headers=headers,
        json={"title": ""},
    )
    assert r.status_code == 422, r.text


def test_workflow_assign_cross_tenant_assignee_denied(api: Api) -> None:
    owner_a = api.signup("Workflow Assign Cross A")
    owner_b = api.signup("Workflow Assign Cross B")
    headers_a = owner_a.auth

    task_id = _create_task(api, headers_a, "Task")

    # Try to assign a user from another tenant
    r = api.client.patch(
        f"/api/v1/workflow/tasks/{task_id}/assign",
        headers=headers_a,
        json={"assignee_id": owner_b.user_id},
    )
    assert r.status_code == 404, r.text


def test_workflow_task_lists_are_paged(api: Api) -> None:
    owner = api.signup("Workflow Paging Owner")
    headers = owner.auth
    created = {_create_task(api, headers, f"Task {i}") for i in range(5)}

    def get(path: str):  # type: ignore[no-untyped-def]
        return api.client.get(f"/api/v1/workflow/tasks{path}", headers=headers)

    default = get("").json()
    assert default["total"] == 5 and default["limit"] == 50 and default["offset"] == 0

    seen: list[str] = []
    for offset in (0, 2, 4):
        page = get(f"?limit=2&offset={offset}").json()
        assert page["total"] == 5 and page["limit"] == 2 and page["offset"] == offset
        seen += [t["id"] for t in page["items"]]
    assert len(seen) == 5 and set(seen) == created  # no repeats, none skipped

    for bad in ("?limit=0", "?limit=101", "?offset=-1"):
        assert get(bad).status_code == 422, bad


def test_workflow_overdue_and_workflow_lists_are_paged(api: Api) -> None:
    owner = api.signup("Workflow Paging Overdue Owner")
    headers = owner.auth
    for i in range(3):
        r = api.client.post(
            "/api/v1/workflow/tasks",
            headers=headers,
            json={
                "title": f"Late {i}",
                "due_at": (datetime.now(UTC) - timedelta(days=i + 1)).isoformat(),
            },
        )
        assert r.status_code == 201, r.text

    first = api.client.get("/api/v1/workflow/tasks/overdue?limit=2", headers=headers).json()
    assert first["total"] == 3 and len(first["items"]) == 2 and first["limit"] == 2
    # oldest due date first
    assert [t["title"] for t in first["items"]] == ["Late 2", "Late 1"]
    rest = api.client.get("/api/v1/workflow/tasks/overdue?limit=2&offset=2", headers=headers).json()
    assert [t["title"] for t in rest["items"]] == ["Late 0"]

    flows = api.client.get("/api/v1/workflows?limit=10", headers=headers)
    assert flows.status_code == 200, flows.text
    body = flows.json()
    assert set(body) == {"items", "total", "limit", "offset"} and body["limit"] == 10
    assert api.client.get("/api/v1/workflows?limit=101", headers=headers).status_code == 422


def test_workflow_reads_are_gated_by_workflow_task_read_not_document_read(api, databases) -> None:  # type: ignore[no-untyped-def]
    owner = api.signup("Workflow Read Permission Org")
    task_id = _create_task(api, owner.auth, "Visible task")

    def reads(account):  # type: ignore[no-untyped-def]
        h = account.auth
        return (
            api.client.get("/api/v1/workflow/tasks", headers=h).status_code,
            api.client.get(f"/api/v1/workflow/tasks/{task_id}", headers=h).status_code,
            api.client.get("/api/v1/workflow/tasks/overdue", headers=h).status_code,
        )

    # A read-only role (no document.write) can read tasks through the new permission.
    auditor = api.invite_and_accept(owner, ["auditor"])
    assert reads(auditor) == (200, 200, 200)
    assert (
        api.client.post(
            "/api/v1/workflow/tasks", headers=auditor.auth, json={"title": "nope"}
        ).status_code
        == 403
    )

    # Revoke only workflow.task.read from the employee role: document.read stays, yet reads stop.
    employee = api.invite_and_accept(owner, ["employee"])
    assert reads(employee) == (200, 200, 200)
    role_filter = "role_id = (SELECT id FROM role WHERE key = 'employee' AND tenant_id IS NULL)"
    with databases.owner.begin() as c:
        c.execute(
            text(
                f"DELETE FROM role_permission WHERE permission_key = 'workflow.task.read' AND {role_filter}"
            )
        )
    try:
        assert reads(employee) == (403, 403, 403)
        assert api.client.get("/api/v1/documents", headers=employee.auth).status_code == 200
    finally:
        with databases.owner.begin() as c:
            c.execute(
                text(
                    "INSERT INTO role_permission (role_id, permission_key) "
                    "SELECT id, 'workflow.task.read' FROM role WHERE key = 'employee' AND tenant_id IS NULL "
                    "ON CONFLICT DO NOTHING"
                )
            )
    assert reads(employee) == (200, 200, 200)
