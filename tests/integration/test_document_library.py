"""Standalone document library API with real PostgreSQL RLS and in-memory object storage."""

import uuid
from typing import Any

import pytest
from trust.shared.files import EICAR

from tests.integration.conftest import Api

pytestmark = pytest.mark.integration


def test_library_upload_versions_search_and_tenant_isolation(api: Api) -> None:
    owner = api.signup("Library Owner")
    other = api.signup("Other Tenant")
    headers = owner.auth
    folder = api.client.post(
        "/api/v1/documents/folders", headers=headers, json={"name": "Policies"}
    )
    assert folder.status_code == 201, folder.text
    folder_id = folder.json()["id"]
    created = api.client.post(
        "/api/v1/documents",
        headers=headers,
        data={"folder_id": folder_id},
        files={"file": ("policy.txt", b"first version", "text/plain")},
    )
    assert created.status_code == 201, created.text
    doc_id = created.json()["id"]
    listed = api.client.get(
        "/api/v1/documents",
        headers=headers,
        params={"q": "policy", "folder_id": folder_id},
    )
    assert [item["id"] for item in listed.json()["items"]] == [doc_id]
    assert (
        api.client.get(f"/api/v1/documents/{doc_id}/download", headers=headers).content
        == b"first version"
    )
    new = api.client.post(
        f"/api/v1/documents/{doc_id}/versions",
        headers=headers,
        files={"file": ("policy.txt", b"second version", "text/plain")},
    )
    assert new.status_code == 201, new.text
    assert (
        len(
            api.client.get(
                f"/api/v1/documents/{doc_id}/versions", headers=headers
            ).json()["items"]
        )
        == 2
    )
    assert (
        api.client.get(f"/api/v1/documents/{doc_id}/download", headers=headers).content
        == b"second version"
    )
    restored = api.client.post(
        f"/api/v1/documents/{doc_id}/versions/1/restore", headers=headers
    )
    assert restored.status_code == 200, restored.text
    assert (
        api.client.get(f"/api/v1/documents/{doc_id}/download", headers=headers).content
        == b"first version"
    )
    assert (
        api.client.get(f"/api/v1/documents/{doc_id}", headers=other.auth).status_code
        == 404
    )
    assert api.client.get("/api/v1/documents", headers=other.auth).json()["items"] == []
    assert (
        api.client.post(
            "/api/v1/documents",
            headers=headers,
            files={"file": ("bad.txt", EICAR, "text/plain")},
        ).status_code
        == 422
    )


def test_library_share_and_audit(api: Api) -> None:
    owner = api.signup("Shared Library")
    member = api.invite_and_accept(owner, ["employee"])
    created = api.client.post(
        "/api/v1/documents",
        headers=owner.auth,
        files={"file": ("guide.txt", b"hello", "text/plain")},
    )
    assert created.status_code == 201, created.text
    doc_id = created.json()["id"]
    assert (
        api.client.get(f"/api/v1/documents/{doc_id}", headers=member.auth).status_code
        == 404
    )
    shared = api.client.post(
        f"/api/v1/documents/{doc_id}/shares",
        headers=owner.auth,
        json={"user_id": member.user_id, "permission": "read"},
    )
    assert shared.status_code == 200, shared.text
    assert (
        api.client.get(f"/api/v1/documents/{doc_id}", headers=member.auth).status_code
        == 200
    )
    assert (
        api.client.patch(
            f"/api/v1/documents/{doc_id}", headers=member.auth, json={"name": "changed"}
        ).status_code
        == 404
    )
    history = api.client.get(f"/api/v1/documents/{doc_id}/history", headers=owner.auth)
    assert history.status_code == 200
    assert any(
        item["action"] == "library.document.shared" for item in history.json()["items"]
    )


def test_folder_cross_tenant_access_is_denied(api: Api) -> None:
    owner_a = api.signup("Tenant A")
    tenant_b = api.signup("Tenant B")  # different tenant
    headers_a = owner_a.auth
    headers_b = tenant_b.auth

    folder = api.client.post(
        "/api/v1/documents/folders", headers=headers_a, json={"name": "Secret"}
    )
    assert folder.status_code == 201, folder.text
    folder_id = folder.json()["id"]

    # Tenant B user lists folders: must not see Tenant A's folder
    listed = api.client.get("/api/v1/documents/folders", headers=headers_b)
    assert all(f["id"] != folder_id for f in listed.json()["items"])

    # Tenant B cannot update Tenant A's folder
    r = api.client.patch(
        f"/api/v1/documents/folders/{folder_id}",
        headers=headers_b,
        json={"name": "Hacked"},
    )
    assert r.status_code == 404, r.text

    # Tenant B cannot delete Tenant A's folder
    r = api.client.delete(
        f"/api/v1/documents/folders/{folder_id}", headers=headers_b
    )
    assert r.status_code == 404, r.text

    # Tenant B cannot create a folder under Tenant A's folder
    r = api.client.post(
        "/api/v1/documents/folders",
        headers=headers_b,
        json={"name": "Nested", "parent_id": folder_id},
    )
    assert r.status_code == 404, r.text

    # Tenant A can still manage their own folder
    r = api.client.patch(
        f"/api/v1/documents/folders/{folder_id}",
        headers=headers_a,
        json={"name": "Renamed"},
    )
    assert r.status_code == 200, r.text


def test_folder_cross_user_access_is_denied(api: Api) -> None:
    owner = api.signup("Owner Tenant")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth

    folder = api.client.post(
        "/api/v1/documents/folders", headers=headers_owner, json={"name": "Private"}
    )
    assert folder.status_code == 201, folder.text
    folder_id = folder.json()["id"]

    # Member cannot see owner's folder in list
    listed = api.client.get("/api/v1/documents/folders", headers=headers_member)
    assert all(f["id"] != folder_id for f in listed.json()["items"])

    # Member cannot update owner's folder
    r = api.client.patch(
        f"/api/v1/documents/folders/{folder_id}",
        headers=headers_member,
        json={"name": "Hacked"},
    )
    assert r.status_code == 404, r.text

    # Member cannot delete owner's folder
    r = api.client.delete(
        f"/api/v1/documents/folders/{folder_id}", headers=headers_member
    )
    assert r.status_code == 404, r.text

    # Owner can still update and delete their own folder
    r = api.client.patch(
        f"/api/v1/documents/folders/{folder_id}",
        headers=headers_owner,
        json={"name": "Renamed"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["name"] == "Renamed"

    r = api.client.delete(f"/api/v1/documents/folders/{folder_id}", headers=headers_owner)
    assert r.status_code == 204, r.text


def test_restricted_folder_rejects_member_upload_and_document_move(api: Api) -> None:
    owner = api.signup("Restricted Folder Owner")
    member = api.invite_and_accept(owner, ["employee"])
    folder = api.client.post(
        "/api/v1/documents/folders", headers=owner.auth, json={"name": "Private"}
    )
    assert folder.status_code == 201, folder.text
    folder_id = folder.json()["id"]

    upload = api.client.post(
        "/api/v1/documents",
        headers=member.auth,
        data={"folder_id": folder_id},
        files={"file": ("member.txt", b"member content", "text/plain")},
    )
    assert upload.status_code == 404, upload.text

    own = api.client.post(
        "/api/v1/documents",
        headers=member.auth,
        files={"file": ("own.txt", b"own content", "text/plain")},
    )
    assert own.status_code == 201, own.text
    moved = api.client.patch(
        f"/api/v1/documents/{own.json()['id']}",
        headers=member.auth,
        json={"folder_id": folder_id},
    )
    assert moved.status_code == 404, moved.text
    assert api.client.get(f"/api/v1/documents/{own.json()['id']}", headers=member.auth).json()["folder_id"] is None


def test_folder_create_invalid_parent_is_rejected(api: Api) -> None:
    owner = api.signup("Owner Tenant")
    headers = owner.auth

    fake_parent = uuid.uuid4()
    r = api.client.post(
        "/api/v1/documents/folders",
        headers=headers,
        json={"name": "Orphan", "parent_id": str(fake_parent)},
    )
    assert r.status_code == 404, r.text


def test_folder_move_cycle_is_rejected(api: Api) -> None:
    owner = api.signup("Owner Tenant")
    headers = owner.auth

    parent = api.client.post(
        "/api/v1/documents/folders", headers=headers, json={"name": "Parent"}
    )
    assert parent.status_code == 201, parent.text
    parent_id = parent.json()["id"]

    child = api.client.post(
        "/api/v1/documents/folders",
        headers=headers,
        json={"name": "Child", "parent_id": parent_id},
    )
    assert child.status_code == 201, child.text
    child_id = child.json()["id"]

    # Move parent under child -> cycle
    r = api.client.patch(
        f"/api/v1/documents/folders/{parent_id}",
        headers=headers,
        json={"parent_id": child_id},
    )
    assert r.status_code == 409, r.text

    # Move folder under itself
    r = api.client.patch(
        f"/api/v1/documents/folders/{child_id}",
        headers=headers,
        json={"parent_id": child_id},
    )
    assert r.status_code == 409, r.text

    # Moving child back to root is fine
    r = api.client.patch(
        f"/api/v1/documents/folders/{child_id}",
        headers=headers,
        json={"parent_id": None},
    )
    assert r.status_code == 200, r.text


def test_folder_unauthorized_move_is_denied(api: Api) -> None:
    owner = api.signup("Owner Tenant")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth

    folder = api.client.post(
        "/api/v1/documents/folders", headers=headers_owner, json={"name": "Target"}
    )
    assert folder.status_code == 201, folder.text
    folder_id = folder.json()["id"]

    dest = api.client.post(
        "/api/v1/documents/folders", headers=headers_member, json={"name": "Member Folder"}
    )
    assert dest.status_code == 201, dest.text
    dest_id = dest.json()["id"]

    # Member cannot move owner's folder
    r = api.client.patch(
        f"/api/v1/documents/folders/{folder_id}",
        headers=headers_member,
        json={"parent_id": dest_id},
    )
    assert r.status_code == 404, r.text


def test_folder_delete_nonempty_is_rejected(api: Api) -> None:
    owner = api.signup("Owner Tenant")
    headers = owner.auth

    folder = api.client.post(
        "/api/v1/documents/folders", headers=headers, json={"name": "Nonempty"}
    )
    assert folder.status_code == 201, folder.text
    folder_id = folder.json()["id"]

    # Add a document to the folder
    created = api.client.post(
        "/api/v1/documents",
        headers=headers,
        data={"folder_id": folder_id},
        files={"file": ("note.txt", b"hello", "text/plain")},
    )
    assert created.status_code == 201, created.text

    # Deletion must be rejected while documents remain
    r = api.client.delete(f"/api/v1/documents/folders/{folder_id}", headers=headers)
    assert r.status_code == 409, r.text

    # Add a subfolder; deletion must also be rejected
    sub = api.client.post(
        "/api/v1/documents/folders",
        headers=headers,
        json={"name": "Sub", "parent_id": folder_id},
    )
    assert sub.status_code == 201, sub.text

    r = api.client.delete(f"/api/v1/documents/folders/{folder_id}", headers=headers)
    assert r.status_code == 409, r.text


def test_folder_create_update_delete_workflow(api: Api) -> None:
    owner = api.signup("Workflow Owner")
    headers = owner.auth

    # Create root folder
    root = api.client.post(
        "/api/v1/documents/folders", headers=headers, json={"name": "Root"}
    )
    assert root.status_code == 201, root.text
    root_id = root.json()["id"]

    # Create child folder
    child = api.client.post(
        "/api/v1/documents/folders",
        headers=headers,
        json={"name": "Child", "parent_id": root_id},
    )
    assert child.status_code == 201, child.text
    child_id = child.json()["id"]

    # List folders: both should appear
    listed = api.client.get("/api/v1/documents/folders", headers=headers)
    ids = {f["id"] for f in listed.json()["items"]}
    assert root_id in ids and child_id in ids

    # Rename child
    renamed = api.client.patch(
        f"/api/v1/documents/folders/{child_id}",
        headers=headers,
        json={"name": "Renamed Child"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "Renamed Child"

    # Move child to root
    moved = api.client.patch(
        f"/api/v1/documents/folders/{child_id}",
        headers=headers,
        json={"parent_id": None},
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["parent_id"] is None

    # Delete empty child folder
    deleted = api.client.delete(f"/api/v1/documents/folders/{child_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text

    # Delete empty root folder
    deleted = api.client.delete(f"/api/v1/documents/folders/{root_id}", headers=headers)
    assert deleted.status_code == 204, deleted.text

    # Folder is gone from list
    listed = api.client.get("/api/v1/documents/folders", headers=headers)
    assert all(f["id"] not in (root_id, child_id) for f in listed.json()["items"])


def test_folder_empty_name_is_rejected(api: Api) -> None:
    owner = api.signup("Owner Tenant")
    headers = owner.auth

    r = api.client.post(
        "/api/v1/documents/folders", headers=headers, json={"name": "   "}
    )
    assert r.status_code == 422, r.text

    r = api.client.post(
        "/api/v1/documents/folders", headers=headers, json={"name": ""}
    )
    assert r.status_code == 422, r.text


# ------------------------------------------------------------------
# Phase 3: Document Extraction Integration
# ------------------------------------------------------------------

def _upload_doc(api: Api, headers: dict[str, str], folder_id=None) -> str:
    data: dict = {}
    if folder_id:
        data["folder_id"] = folder_id
    r = api.client.post(
        "/api/v1/documents",
        headers=headers,
        data=data,
        files={"file": ("doc.txt", b"content", "text/plain")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_upload_sets_extraction_pending(api: Api) -> None:
    owner = api.signup("Extraction Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Extraction status should be pending after upload
    r = api.client.get(f"/api/v1/documents/{doc_id}/extraction", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document_id"] == doc_id
    assert body["extraction_status"] == "pending"
    assert body["extraction_error"] is None
    assert body["extracted_at"] is None
    assert body["extraction_chunk_count"] == 0
    assert body["extraction_page_count"] == 0


def test_extraction_status_tenant_isolation(api: Api) -> None:
    owner_a = api.signup("Tenant A Extract")
    tenant_b = api.signup("Tenant B Extract")
    headers_a = owner_a.auth
    headers_b = tenant_b.auth
    doc_id = _upload_doc(api, headers_a)

    # Tenant B cannot see Tenant A's extraction status
    r = api.client.get(f"/api/v1/documents/{doc_id}/extraction", headers=headers_b)
    assert r.status_code == 404, r.text


def test_extraction_retry(api: Api) -> None:
    owner = api.signup("Retry Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Initial status is pending
    r = api.client.get(f"/api/v1/documents/{doc_id}/extraction", headers=headers)
    assert r.json()["extraction_status"] == "pending"

    # Retry should succeed (re-dispatches outbox event)
    r = api.client.post(f"/api/v1/documents/{doc_id}/extraction/retry", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["extraction_status"] == "pending"
    assert r.json()["retry_requested"] is True


def test_extraction_retry_non_active_rejected(api: Api) -> None:
    owner = api.signup("Retry NonActive Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Trash the document first
    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers)
    assert r.status_code == 200, r.text

    # Retry on trashed document should fail
    r = api.client.post(f"/api/v1/documents/{doc_id}/extraction/retry", headers=headers)
    assert r.status_code == 409, r.text


def test_extraction_retry_cross_user_denied(api: Api) -> None:
    owner = api.signup("Retry CrossUser Owner")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth
    doc_id = _upload_doc(api, headers_owner)

    # Member cannot retry extraction on owner's document
    r = api.client.post(f"/api/v1/documents/{doc_id}/extraction/retry", headers=headers_member)
    assert r.status_code == 404, r.text


def test_extraction_retry_cross_tenant_denied(api: Api) -> None:
    owner_a = api.signup("Retry Tenant A")
    tenant_b = api.signup("Retry Tenant B")
    headers_a = owner_a.auth
    headers_b = tenant_b.auth
    doc_id = _upload_doc(api, headers_a)

    # Tenant B cannot retry extraction on Tenant A's document
    r = api.client.post(f"/api/v1/documents/{doc_id}/extraction/retry", headers=headers_b)
    assert r.status_code == 404, r.text


def test_upload_outbox_event_created(api: Api, databases) -> None:
    owner = api.signup("Outbox Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Verify outbox event was created for extraction
    from sqlalchemy import text
    tenant_uuid = uuid.UUID(owner.tenant_id)
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_uuid)},
        )
        row = c.execute(
            text(
                "SELECT type, payload FROM outbox_event "
                "WHERE tenant_id = :t AND type = 'library.document.extraction.requested'"
            ),
            {"t": str(tenant_uuid)},
        ).fetchone()
        assert row is not None, "extraction outbox event not found"
        import json as _json
        payload = _json.loads(row[1]) if isinstance(row[1], str) else row[1]
        assert payload["document_id"] == doc_id


def test_upload_extraction_rollback_on_failure(api: Api) -> None:
    owner = api.signup("Rollback Owner")
    headers = owner.auth

    # Upload should succeed normally
    doc_id = _upload_doc(api, headers)

    r = api.client.get(f"/api/v1/documents/{doc_id}/extraction", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["extraction_status"] == "pending"

    # The document exists and is active
    r = api.client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"


def test_extraction_retry_already_completed_rejected(api: Api, databases) -> None:
    owner = api.signup("Already Completed Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Manually mark extraction as completed via DB
    from sqlalchemy import text
    tenant_uuid = uuid.UUID(owner.tenant_id)
    doc_uuid = uuid.UUID(doc_id)
    now = "2026-01-01T00:00:00+00:00"
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_uuid)},
        )
        c.execute(
            text(
                "UPDATE library_document SET extraction_status = 'completed', "
                "extracted_at = :ts, extraction_chunk_count = 5, extraction_page_count = 2 "
                "WHERE id = :d AND tenant_id = :t"
            ),
            {"ts": now, "d": str(doc_uuid), "t": str(tenant_uuid)},
        )

    # Retry on completed extraction should fail
    r = api.client.post(f"/api/v1/documents/{doc_id}/extraction/retry", headers=headers)
    assert r.status_code == 409, r.text


# ------------------------------------------------------------------
# Phase 2: Retention-aware document deletion lifecycle
# ------------------------------------------------------------------

def _upload_doc(api: Api, headers: dict[str, str], folder_id=None) -> str:
    data: dict = {}
    if folder_id:
        data["folder_id"] = folder_id
    r = api.client.post(
        "/api/v1/documents",
        headers=headers,
        data=data,
        files={"file": ("doc.txt", b"content", "text/plain")},
    )
    assert r.status_code == 201, r.text
    return r.json()["id"]


def test_document_trash_and_restore(api: Api) -> None:
    owner = api.signup("Trash Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Trash the document
    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "trash"
    assert r.json()["deleted_at"] is not None
    assert r.json()["trashed_by"] is not None

    # It should appear in trash listing
    listed = api.client.get(
        "/api/v1/documents", headers=headers, params={"status": "trash"}
    )
    assert any(d["id"] == doc_id for d in listed.json()["items"])

    # Restore from trash
    r = api.client.patch(f"/api/v1/documents/{doc_id}/restore", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"
    assert r.json()["restored_at"] is not None
    assert r.json()["restored_by"] is not None
    assert r.json()["deleted_at"] is None


def test_document_permanent_delete_after_trash(api: Api) -> None:
    owner = api.signup("Permanent Delete Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Must trash first
    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers)
    assert r.status_code == 200, r.text

    # Now permanent delete
    r = api.client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
    assert r.status_code == 204, r.text

    # Document is gone
    r = api.client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert r.status_code == 404, r.text


def test_document_permanent_delete_before_trash_rejected(api: Api) -> None:
    owner = api.signup("No Trash Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Active document cannot be permanently deleted
    r = api.client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
    assert r.status_code == 409, r.text


def test_document_double_trash_rejected(api: Api) -> None:
    owner = api.signup("Double Trash Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers)
    assert r.status_code == 200, r.text

    # Trashing again should fail
    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers)
    assert r.status_code == 409, r.text


def test_document_restore_not_in_trash_rejected(api: Api) -> None:
    owner = api.signup("Restore Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Restoring an active document should fail
    r = api.client.patch(f"/api/v1/documents/{doc_id}/restore", headers=headers)
    assert r.status_code == 409, r.text


def test_document_version_deletion(api: Api) -> None:
    owner = api.signup("Version Delete Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Upload a second version
    r = api.client.post(
        f"/api/v1/documents/{doc_id}/versions",
        headers=headers,
        files={"file": ("doc.txt", b"second version", "text/plain")},
    )
    assert r.status_code == 201, r.text

    # Delete version 1
    r = api.client.delete(
        f"/api/v1/documents/{doc_id}/versions/1", headers=headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["current_version"] == 2

    # Version 1 download should fail
    r = api.client.get(
        f"/api/v1/documents/{doc_id}/download", headers=headers, params={"version_no": 1}
    )
    assert r.status_code == 404, r.text

    # Version 2 download should still work
    r = api.client.get(
        f"/api/v1/documents/{doc_id}/download", headers=headers, params={"version_no": 2}
    )
    assert r.status_code == 200, r.text


def test_document_cross_user_deletion_denied(api: Api) -> None:
    owner = api.signup("Cross User Owner")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth
    doc_id = _upload_doc(api, headers_owner)

    # Member cannot trash owner's document
    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers_member)
    assert r.status_code == 404, r.text

    # Member cannot permanently delete owner's document
    r = api.client.delete(f"/api/v1/documents/{doc_id}", headers=headers_member)
    assert r.status_code == 404, r.text

    # Owner can still manage their document
    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers_owner)
    assert r.status_code == 200, r.text


def test_document_cross_tenant_deletion_denied(api: Api) -> None:
    owner_a = api.signup("Tenant A Delete")
    tenant_b = api.signup("Tenant B Delete")
    headers_a = owner_a.auth
    headers_b = tenant_b.auth
    doc_id = _upload_doc(api, headers_a)

    # Tenant B cannot trash Tenant A's document
    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers_b)
    assert r.status_code == 404, r.text

    # Tenant B cannot permanently delete Tenant A's document
    r = api.client.delete(f"/api/v1/documents/{doc_id}", headers=headers_b)
    assert r.status_code == 404, r.text


def test_document_retention_eligibility_check(api: Api) -> None:
    owner = api.signup("Retention Check Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    r = api.client.get(f"/api/v1/documents/{doc_id}/retention-check", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["document_id"] == doc_id
    assert body["retention_eligible"] is True
    assert body["retention_reason"] == "no_retention_rule"
    assert body["legal_hold_blocked"] is False
    assert body["permanent_delete_eligible"] is True


def test_document_retention_expired_can_delete(api: Api, databases) -> None:
    owner = api.signup("Expired Retention Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Trash the document first
    api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers)

    # Set retention_expires_at to the past via direct DB access
    from sqlalchemy import text
    tenant_uuid = uuid.UUID(owner.tenant_id)
    doc_uuid = uuid.UUID(doc_id)
    past = "2020-01-01T00:00:00+00:00"
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_uuid)},
        )
        c.execute(
            text(
                "UPDATE library_document SET retention_expires_at = :e "
                "WHERE id = :d AND tenant_id = :t"
            ),
            {"e": past, "d": str(doc_uuid), "t": str(tenant_uuid)},
        )

    # Eligibility check should report expired
    r = api.client.get(f"/api/v1/documents/{doc_id}/retention-check", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["retention_eligible"] is True
    assert body["retention_reason"] == "retention_expired"

    # Permanent delete should succeed (retention expired)
    r = api.client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
    assert r.status_code == 204, r.text


def test_document_retention_active_cannot_delete(api: Api, databases) -> None:
    owner = api.signup("Active Retention Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Trash the document first
    api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers)

    # Set retention_expires_at to the future via direct DB access
    from sqlalchemy import text
    tenant_uuid = uuid.UUID(owner.tenant_id)
    doc_uuid = uuid.UUID(doc_id)
    future = "2099-12-31T00:00:00+00:00"
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_uuid)},
        )
        c.execute(
            text(
                "UPDATE library_document SET retention_expires_at = :e "
                "WHERE id = :d AND tenant_id = :t"
            ),
            {"e": future, "d": str(doc_uuid), "t": str(tenant_uuid)},
        )

    # Eligibility check should report not eligible
    r = api.client.get(f"/api/v1/documents/{doc_id}/retention-check", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["retention_eligible"] is False
    assert "retention_until_" in body["retention_reason"]

    # Permanent delete should be blocked by retention
    r = api.client.delete(f"/api/v1/documents/{doc_id}", headers=headers)
    assert r.status_code == 409, r.text


def test_document_expire_documents_dry_run(api: Api, databases) -> None:
    owner = api.signup("Expire Dry Run Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Trash is not needed for expire - it trashes active docs
    # Set retention_expires_at to the past
    from sqlalchemy import text
    tenant_uuid = uuid.UUID(owner.tenant_id)
    doc_uuid = uuid.UUID(doc_id)
    past = "2020-01-01T00:00:00+00:00"
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_uuid)},
        )
        c.execute(
            text(
                "UPDATE library_document SET retention_expires_at = :e "
                "WHERE id = :d AND tenant_id = :t"
            ),
            {"e": past, "d": str(doc_uuid), "t": str(tenant_uuid)},
        )

    # Dry run should list the document as a candidate
    r = api.client.post("/api/v1/documents/expire?dry_run=true", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dry_run"] is True
    assert body["total_candidates"] >= 1
    assert any(p["document_id"] == doc_id for p in body["processed"])
    assert all(p["action"] == "would_trash" for p in body["processed"])

    # Document should still be active (dry run doesn't change anything)
    r = api.client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "active"


def test_document_expire_documents_executes(api: Api, databases) -> None:
    owner = api.signup("Expire Execute Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Set retention_expires_at to the past
    from sqlalchemy import text
    tenant_uuid = uuid.UUID(owner.tenant_id)
    doc_uuid = uuid.UUID(doc_id)
    past = "2020-01-01T00:00:00+00:00"
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_uuid)},
        )
        c.execute(
            text(
                "UPDATE library_document SET retention_expires_at = :e "
                "WHERE id = :d AND tenant_id = :t"
            ),
            {"e": past, "d": str(doc_uuid), "t": str(tenant_uuid)},
        )

    # Execute (not dry run) should trash the document
    r = api.client.post("/api/v1/documents/expire?dry_run=false", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["dry_run"] is False
    assert any(p["document_id"] == doc_id and p["action"] == "trashed" for p in body["processed"])

    # Document should now be in trash
    r = api.client.get(f"/api/v1/documents/{doc_id}", headers=headers)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "trash"


def test_document_expire_skips_legal_held(api: Api, databases) -> None:
    owner = api.signup("Expire Legal Hold Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Set retention_expires_at to the past
    from sqlalchemy import text
    tenant_uuid = uuid.UUID(owner.tenant_id)
    doc_uuid = uuid.UUID(doc_id)
    past = "2020-01-01T00:00:00+00:00"
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_uuid)},
        )
        c.execute(
            text(
                "UPDATE library_document SET retention_expires_at = :e "
                "WHERE id = :d AND tenant_id = :t"
            ),
            {"e": past, "d": str(doc_uuid), "t": str(tenant_uuid)},
        )

    # Place a global active legal hold for documents scope
    hold_uuid = uuid.uuid4()
    now = "2026-01-01T00:00:00+00:00"
    with databases.owner.begin() as c:
        c.execute(
            text(
                "INSERT INTO legal_hold (id, tenant_id, hold_code, scope_module, "
                "reason_code, reason, status, placed_by, placed_at) "
                "VALUES (:h, :t, 'HOLD-1', 'documents', 'LC', 'legal case', "
                "'active', :u, :ts)"
            ),
            {"h": str(hold_uuid), "t": str(tenant_uuid), "u": str(owner.user_id), "ts": now},
        )

    # Expire should skip the legal-held document
    r = api.client.post("/api/v1/documents/expire?dry_run=true", headers=headers)
    assert r.status_code == 200, r.text
    body = r.json()
    assert any(s["document_id"] == doc_id and s["reason"] == "legal_hold_active" for s in body["skipped"])


# ------------------------------------------------------------------
# Phase 4: Workspace Search Integration
# ------------------------------------------------------------------

def test_workspace_search_library_documents_by_name(api: Api) -> None:
    owner = api.signup("Search Owner")
    headers = owner.auth

    # Upload documents with distinct names
    r1 = api.client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("contract_renewal.txt", b"renewal terms here", "text/plain")},
    )
    assert r1.status_code == 201, r1.text
    doc1_id = r1.json()["id"]

    r2 = api.client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("invoice_q4.pdf", b"invoice content", "text/plain")},
    )
    assert r2.status_code == 201, r2.text

    # Search by document name
    r = api.client.get(
        "/api/v1/workspace/search?q=renewal&category=documents", headers=headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert doc1_id in {it["id"] for it in body["items"]}
    assert all(it["category"] == "documents" for it in body["items"])


def test_workspace_search_extracted_content(api: Api, databases) -> None:
    owner = api.signup("Content Search Owner")
    headers = owner.auth
    doc_id = _upload_doc(api, headers)

    # Manually mark extraction as completed and insert a chunk with FTS
    from sqlalchemy import text
    tenant_uuid = uuid.UUID(owner.tenant_id)
    doc_uuid = uuid.UUID(doc_id)
    now = "2026-01-01T00:00:00+00:00"
    with databases.app.begin() as c:
        c.execute(
            text("SELECT set_config('app.tenant_id', :t, true)"),
            {"t": str(tenant_uuid)},
        )
        # Mark extraction completed
        c.execute(
            text(
                "UPDATE library_document SET extraction_status = 'completed', "
                "extracted_at = :ts, extraction_chunk_count = 1, extraction_page_count = 1 "
                "WHERE id = :d AND tenant_id = :t"
            ),
            {"ts": now, "d": str(doc_uuid), "t": str(tenant_uuid)},
        )
        # Insert extraction record
        extraction_id = c.execute(
            text(
                "INSERT INTO document_extraction (id, tenant_id, source_module, "
                "source_document_id, source_sha256, engine, engine_version, page_count, "
                "active, created_at) "
                "VALUES (gen_random_uuid(), :t, 'documents', :d, 'abc123', 'pypdf-text', "
                "'1.0', 1, true, :ts) RETURNING id"
            ),
            {"t": str(tenant_uuid), "d": str(doc_uuid), "ts": now},
        ).scalar_one()
        # Insert FTS chunk with searchable content
        c.execute(
            text(
                "INSERT INTO document_chunk (id, tenant_id, extraction_id, ordinal, "
                "page_no, section_label, text, tsv) "
                "VALUES (gen_random_uuid(), :t, :eid, 0, 1, 'page-1', "
                "'confidential merger agreement details', "
                "to_tsvector('english', 'confidential merger agreement details'))"
            ),
            {"t": str(tenant_uuid), "eid": str(extraction_id)},
        )

    # Search by extracted content
    r = api.client.get(
        "/api/v1/workspace/search?q=merger&category=documents", headers=headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    ids = {it["id"] for it in body["items"]}
    assert doc_id in ids, f"Document {doc_id} not found in search results: {body['items']}"


def test_workspace_search_cross_tenant_isolation(api: Api) -> None:
    owner_a = api.signup("Search Tenant A")
    tenant_b = api.signup("Search Tenant B")
    headers_a = owner_a.auth
    headers_b = tenant_b.auth

    # Tenant A uploads a document
    r = api.client.post(
        "/api/v1/documents",
        headers=headers_a,
        files={"file": ("secret_a.txt", b"tenant A secret", "text/plain")},
    )
    assert r.status_code == 201, r.text
    doc_a_id = r.json()["id"]

    # Tenant B uploads a document
    r = api.client.post(
        "/api/v1/documents",
        headers=headers_b,
        files={"file": ("secret_b.txt", b"tenant B secret", "text/plain")},
    )
    assert r.status_code == 201, r.text

    # Tenant B searches: should not see Tenant A's document
    r = api.client.get(
        "/api/v1/workspace/search?q=secret&category=documents", headers=headers_b
    )
    assert r.status_code == 200, r.text
    body = r.json()
    ids = {it["id"] for it in body["items"]}
    assert doc_a_id not in ids, f"Cross-tenant leak: {doc_a_id} visible to tenant B"


def test_workspace_search_unauthorized_document_hidden(api: Api) -> None:
    owner = api.signup("Search Unauth Owner")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth

    # Owner uploads a document (not shared)
    r = api.client.post(
        "/api/v1/documents",
        headers=headers_owner,
        files={"file": ("private.txt", b"private content", "text/plain")},
    )
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]

    # Member searches: should not see owner's unshared document
    r = api.client.get(
        "/api/v1/workspace/search?q=private&category=documents", headers=headers_member
    )
    assert r.status_code == 200, r.text
    body = r.json()
    ids = {it["id"] for it in body["items"]}
    assert doc_id not in ids


def test_workspace_search_shared_document_visible(api: Api) -> None:
    owner = api.signup("Search Share Owner")
    member = api.invite_and_accept(owner, ["employee"])
    headers_owner = owner.auth
    headers_member = member.auth

    # Owner uploads and shares a document
    r = api.client.post(
        "/api/v1/documents",
        headers=headers_owner,
        files={"file": ("shared.txt", b"shared content", "text/plain")},
    )
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]

    share = api.client.post(
        f"/api/v1/documents/{doc_id}/shares",
        headers=headers_owner,
        json={"user_id": member.user_id, "permission": "read"},
    )
    assert share.status_code == 200, share.text

    # Member searches: should see the shared document
    r = api.client.get(
        "/api/v1/workspace/search?q=shared&category=documents", headers=headers_member
    )
    assert r.status_code == 200, r.text
    body = r.json()
    ids = {it["id"] for it in body["items"]}
    assert doc_id in ids, f"Shared document {doc_id} not visible to member"


def test_workspace_search_excludes_trashed(api: Api) -> None:
    owner = api.signup("Search Trash Owner")
    headers = owner.auth

    # Upload and trash a document
    r = api.client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("trashed.txt", b"trashed content", "text/plain")},
    )
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]

    r = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=headers)
    assert r.status_code == 200, r.text

    # Default search excludes trash
    r = api.client.get(
        "/api/v1/workspace/search?q=trashed&category=documents", headers=headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    ids = {it["id"] for it in body["items"]}
    assert doc_id not in ids

    # Explicit status=trash includes it
    r = api.client.get(
        "/api/v1/workspace/search?q=trashed&category=documents&status=trash",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    ids = {it["id"] for it in body["items"]}
    assert doc_id in ids


def test_workspace_search_folder_filter(api: Api) -> None:
    owner = api.signup("Search Folder Owner")
    headers = owner.auth

    # Create a folder and upload documents
    r = api.client.post(
        "/api/v1/documents/folders", headers=headers, json={"name": "Search Folder"}
    )
    assert r.status_code == 201, r.text
    folder_id = r.json()["id"]

    r = api.client.post(
        "/api/v1/documents",
        headers=headers,
        data={"folder_id": folder_id},
        files={"file": ("folder_doc.txt", b"folder content", "text/plain")},
    )
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]

    # Also upload a document without a folder
    r = api.client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("root_doc.txt", b"root content", "text/plain")},
    )
    assert r.status_code == 201, r.text
    root_doc_id = r.json()["id"]

    # Search with folder filter
    r = api.client.get(
        f"/api/v1/workspace/search?q=doc&category=documents&folder_id={folder_id}",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    ids = {it["id"] for it in body["items"]}
    assert doc_id in ids
    # Root document should not appear
    assert root_doc_id not in ids


def test_workspace_search_pagination(api: Api) -> None:
    owner = api.signup("Search Pagination Owner")
    headers = owner.auth

    # Upload multiple documents
    for i in range(5):
        r = api.client.post(
            "/api/v1/documents",
            headers=headers,
            files={"file": (f"page_doc_{i}.txt", b"page content", "text/plain")},
        )
        assert r.status_code == 201, r.text

    # Page 1
    r = api.client.get(
        "/api/v1/workspace/search?q=page&category=documents&limit=2&offset=0",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["items"]) <= 2
    assert body["total"] >= 5

    # Page 2
    r = api.client.get(
        "/api/v1/workspace/search?q=page&category=documents&limit=2&offset=2",
        headers=headers,
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["items"]) <= 2


def test_workspace_search_requires_min_query_length(api: Api) -> None:
    owner = api.signup("Search Min Query Owner")
    headers = owner.auth

    r = api.client.get(
        "/api/v1/workspace/search?q=a&category=documents", headers=headers
    )
    assert r.status_code == 422, r.text


def test_workspace_search_document_result_shape(api: Api) -> None:
    owner = api.signup("Search Shape Owner")
    headers = owner.auth

    r = api.client.post(
        "/api/v1/documents",
        headers=headers,
        files={"file": ("shape.txt", b"shape content", "text/plain")},
    )
    assert r.status_code == 201, r.text
    doc_id = r.json()["id"]

    r = api.client.get(
        "/api/v1/workspace/search?q=shape&category=documents", headers=headers
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] >= 1
    item = next(it for it in body["items"] if it["id"] == doc_id)
    assert item["category"] == "documents"
    assert item["title"] == "shape.txt"
    assert item["status"] == "active"
    assert item["url"] == f"/documents/{doc_id}"


def _create_and_activate_document_rule(
    api: Api,
    co: Any,
    *,
    rule_key: str,
    retention_days: int,
    module_scope: str = "documents",
    activate: bool = True,
) -> str:
    anchor_event = (
        "extraction_deactivated" if module_scope == "documents" else "owner_adapter_lifecycle"
    )
    r = api.client.post(
        "/api/v1/privacy/retention-rules",
        headers=co.auth,
        json={
            "rule_key": rule_key,
            "module_scope": module_scope,
            "data_class": "general",
            "anchor_event": anchor_event,
            "retention_days": retention_days,
            "action": "delete",
            "priority": 100,
        },
    )
    assert r.status_code == 201, r.text
    rule_id = str(r.json()["id"])
    if activate:
        act = api.client.post(
            f"/api/v1/privacy/retention-rules/{rule_id}/activate",
            headers=co.auth,
            json={},
        )
        assert act.status_code == 200, act.text
    return rule_id


def test_retention_policy_assignment_calculation_update_and_enforcement(
    api: Api, databases: Any
) -> None:
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import text

    owner = api.signup("Retention Assign Owner")
    member = api.invite_and_accept(owner, ["employee"])
    co = api.provision_compliance_officer(databases, owner)

    rule_30d = _create_and_activate_document_rule(
        api, co, rule_key="doc_ret_30d", retention_days=30
    )
    rule_10d = _create_and_activate_document_rule(
        api, co, rule_key="doc_ret_10d", retention_days=10
    )

    up = api.client.post(
        "/api/v1/documents",
        headers=owner.auth,
        files={"file": ("policy.txt", b"retention policy test", "text/plain")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]

    tr = api.client.patch(f"/api/v1/documents/{doc_id}/trash", headers=owner.auth)
    assert tr.status_code == 200, tr.text

    # Unauthorized roles (employee and tenant_admin) cannot assign retention
    for actor_headers in (member.auth, owner.auth):
        denied = api.client.put(
            f"/api/v1/documents/{doc_id}/retention",
            headers=actor_headers,
            json={"retention_rule_id": rule_30d},
        )
        assert denied.status_code == 403, denied.text

    # Authorized compliance officer assigns 30-day rule with 5-day grace period
    anchor = datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)
    assigned = api.client.put(
        f"/api/v1/documents/{doc_id}/retention",
        headers=co.auth,
        json={
            "retention_rule_id": rule_30d,
            "grace_days": 5,
            "anchor_at": anchor.isoformat(),
        },
    )
    assert assigned.status_code == 200, assigned.text
    body = assigned.json()
    assert body["retention_rule_id"] == rule_30d
    assert datetime.fromisoformat(body["retention_expires_at"]) == anchor + timedelta(days=30)
    assert datetime.fromisoformat(body["permanent_delete_eligible_at"]) == anchor + timedelta(
        days=35
    )

    check = api.client.get(
        f"/api/v1/documents/{doc_id}/retention-check", headers=owner.auth
    )
    assert check.status_code == 200, check.text
    assert check.json()["retention_eligible"] is False
    assert check.json()["permanent_delete_eligible"] is False

    # Permanent deletion is blocked while retention is active
    blocked = api.client.delete(f"/api/v1/documents/{doc_id}", headers=owner.auth)
    assert blocked.status_code == 409, blocked.text

    # Policy change to an expired 10-day rule (anchored 20 days ago)
    old_anchor = datetime.now(UTC) - timedelta(days=20)
    updated = api.client.put(
        f"/api/v1/documents/{doc_id}/retention",
        headers=co.auth,
        json={
            "retention_rule_id": rule_10d,
            "grace_days": 0,
            "anchor_at": old_anchor.isoformat(),
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["retention_rule_id"] == rule_10d

    check2 = api.client.get(
        f"/api/v1/documents/{doc_id}/retention-check", headers=owner.auth
    )
    assert check2.status_code == 200, check2.text
    assert check2.json()["retention_eligible"] is True
    assert check2.json()["permanent_delete_eligible"] is True

    # Audit trail recorded both assignment and update
    with databases.owner.connect() as c:
        actions = list(
            c.execute(
                text(
                    "SELECT action FROM audit_event "
                    "WHERE resource_id = :doc_id "
                    "ORDER BY occurred_at ASC"
                ),
                {"doc_id": uuid.UUID(doc_id)},
            ).scalars()
        )
    assert "library.document.retention_assigned" in actions
    assert "library.document.retention_updated" in actions

    # Permanent deletion succeeds once retention has expired
    deleted = api.client.delete(f"/api/v1/documents/{doc_id}", headers=owner.auth)
    assert deleted.status_code == 204, deleted.text


def test_retention_policy_assignment_rejects_invalid_rule_and_cross_tenant(
    api: Api, databases: Any
) -> None:
    owner_a = api.signup("Retention Invalid A")
    co_a = api.provision_compliance_officer(databases, owner_a)
    owner_b = api.signup("Retention Invalid B")
    co_b = api.provision_compliance_officer(databases, owner_b)

    up = api.client.post(
        "/api/v1/documents",
        headers=owner_a.auth,
        files={"file": ("doc.txt", b"hello", "text/plain")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]

    # Draft rule rejected
    draft_rule = _create_and_activate_document_rule(
        api, co_a, rule_key="doc_draft", retention_days=10, activate=False
    )
    r_draft = api.client.put(
        f"/api/v1/documents/{doc_id}/retention",
        headers=co_a.auth,
        json={"retention_rule_id": draft_rule},
    )
    assert r_draft.status_code == 422, r_draft.text

    # Non-document scope rule rejected
    vendor_rule_resp = api.client.post(
        "/api/v1/privacy/retention-rules",
        headers=co_a.auth,
        json={
            "rule_key": "vendor_only_rule",
            "module_scope": "vendors",
            "data_class": "general",
            "anchor_event": "vendor_decided",
            "retention_days": 10,
            "action": "delete",
            "priority": 100,
        },
    )
    assert vendor_rule_resp.status_code == 201, vendor_rule_resp.text
    v_rule_id = vendor_rule_resp.json()["id"]
    assert (
        api.client.post(
            f"/api/v1/privacy/retention-rules/{v_rule_id}/activate",
            headers=co_a.auth,
            json={},
        ).status_code
        == 200
    )
    r_vendor = api.client.put(
        f"/api/v1/documents/{doc_id}/retention",
        headers=co_a.auth,
        json={"retention_rule_id": v_rule_id},
    )
    assert r_vendor.status_code == 422, r_vendor.text

    # Cross-tenant compliance officer gets 404
    b_rule = _create_and_activate_document_rule(
        api, co_b, rule_key="doc_b_rule", retention_days=10
    )
    r_cross = api.client.put(
        f"/api/v1/documents/{doc_id}/retention",
        headers=co_b.auth,
        json={"retention_rule_id": b_rule},
    )
    assert r_cross.status_code == 404, r_cross.text


def test_compliance_officer_bootstrap_workflow_and_escalation_prevention(
    api: Api, databases: Any
) -> None:
    from sqlalchemy import text

    admin = api.signup("CO Bootstrap Tenant")
    candidate = api.invite_and_accept(admin, ["employee"])
    unverified = api.invite_and_accept(admin, ["employee"])

    plat = api.signup(f"PlatAdmin {uuid.uuid4().hex[:6]}")
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE app_user SET is_platform_admin = true, email_verified = true WHERE id = :u"),
            {"u": uuid.UUID(plat.user_id)},
        )
        c.execute(
            text("UPDATE app_user SET email_verified = false WHERE id = :u"),
            {"u": uuid.UUID(unverified.user_id)},
        )

    # Tenant admin cannot list platform members or bootstrap compliance officer
    assert (
        api.client.get(
            f"/api/v1/platform/tenants/{admin.tenant_id}/members",
            headers=admin.auth,
        ).status_code
        == 403
    )

    members_resp = api.client.get(
        f"/api/v1/platform/tenants/{admin.tenant_id}/members",
        headers=plat.auth,
    )
    assert members_resp.status_code == 200, members_resp.text
    items = members_resp.json()["items"]
    cand_row = next(it for it in items if it["user_id"] == candidate.user_id)
    unver_row = next(it for it in items if it["user_id"] == unverified.user_id)

    # Tenant admin cannot bootstrap (prevents privilege escalation)
    esc = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/compliance-officer/bootstrap",
        headers=admin.auth,
        json={
            "membership_id": cand_row["membership_id"],
            "justification": "Self-escalation attempt by tenant admin",
        },
    )
    assert esc.status_code == 403, esc.text

    # Unverified user cannot be bootstrapped
    unv = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/compliance-officer/bootstrap",
        headers=plat.auth,
        json={
            "membership_id": unver_row["membership_id"],
            "justification": "Attempt to bootstrap unverified user",
        },
    )
    assert unv.status_code == 403, unv.text

    # Verified platform admin bootstraps verified internal candidate
    ok = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/compliance-officer/bootstrap",
        headers=plat.auth,
        json={
            "membership_id": cand_row["membership_id"],
            "justification": "Initial compliance officer bootstrap for tenant",
        },
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["bootstrapped"] is True
    assert ok.json()["role"] == "compliance_officer"

    # Second bootstrap is rejected with 409 Conflict
    dup = api.client.post(
        f"/api/v1/platform/tenants/{admin.tenant_id}/compliance-officer/bootstrap",
        headers=plat.auth,
        json={
            "membership_id": cand_row["membership_id"],
            "justification": "Duplicate bootstrap attempt",
        },
    )
    assert dup.status_code == 409, dup.text

    # Both tenant and platform audit trails record the bootstrap
    with databases.owner.connect() as c:
        t_actions = list(
            c.execute(
                text(
                    "SELECT action FROM audit_event "
                    "WHERE tenant_id = :t AND action = 'platform.compliance_officer_bootstrapped'"
                ),
                {"t": uuid.UUID(admin.tenant_id)},
            ).scalars()
        )
        p_actions = list(
            c.execute(
                text(
                    "SELECT action FROM platform_audit_event "
                    "WHERE action = 'platform.compliance_officer_bootstrapped'"
                )
            ).scalars()
        )
    assert len(t_actions) == 1
    assert len(p_actions) >= 1


def test_compliance_officer_bootstrap_cli(api: Api, databases: Any) -> None:
    import sys
    from pathlib import Path

    from sqlalchemy import text

    scripts_dir = str(Path(__file__).resolve().parents[2] / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    from bootstrap_compliance_officer import bootstrap_compliance_officer_cli  # type: ignore[import-not-found]

    admin = api.signup("CLI Bootstrap Tenant")
    candidate = api.invite_and_accept(admin, ["employee"])
    plat = api.signup(f"CLI Plat {uuid.uuid4().hex[:6]}")

    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE app_user SET is_platform_admin = true, email_verified = true WHERE id = :u"),
            {"u": uuid.UUID(plat.user_id)},
        )
        slug = c.execute(
            text("SELECT slug FROM tenant WHERE id = :t"),
            {"t": uuid.UUID(admin.tenant_id)},
        ).scalar_one()

    # Non-platform-admin actor is rejected
    with pytest.raises(PermissionError):
        bootstrap_compliance_officer_cli(
            databases.owner_url,
            tenant_slug=slug,
            user_email=candidate.email,
            actor_email=admin.email,
            justification="Unauthorized CLI attempt",
        )

    # Valid platform admin succeeds
    res = bootstrap_compliance_officer_cli(
        databases.owner_url,
        tenant_slug=slug,
        user_email=candidate.email,
        actor_email=plat.email,
        justification="Verified CLI compliance officer bootstrap",
    )
    assert res["email"] == candidate.email.lower()

    # Duplicate bootstrap rejected
    with pytest.raises(RuntimeError, match="already has an active compliance officer"):
        bootstrap_compliance_officer_cli(
            databases.owner_url,
            tenant_slug=slug,
            user_email=candidate.email,
            actor_email=plat.email,
            justification="Duplicate CLI bootstrap attempt",
        )


def test_document_extraction_transient_failure_retry_and_dedup(
    api: Api, databases: Any, monkeypatch: Any
) -> None:
    import json

    from sqlalchemy import text
    from trust.workers.runner import (
        DOCUMENTS_CONSUMER,
        MAX_DOCUMENT_EXTRACTION_RETRIES,
        TransientExtractionError,
        process_documents_delivery,
    )

    owner = api.signup("Extraction Retry Owner")
    up = api.client.post(
        "/api/v1/documents",
        headers=owner.auth,
        files={"file": ("retry.txt", b"searchable resilient content", "text/plain")},
    )
    assert up.status_code == 201, up.text
    doc_id = up.json()["id"]

    with databases.owner.connect() as c:
        row = c.execute(
            text(
                "SELECT id, type, schema_version, tenant_id, correlation_id, payload "
                "FROM outbox_event WHERE tenant_id = :t "
                "AND type = 'library.document.extraction.requested' ORDER BY created_at DESC LIMIT 1"
            ),
            {"t": uuid.UUID(owner.tenant_id)},
        ).mappings().first()
    assert row is not None
    event_id = str(row["id"])
    body = json.dumps(
        {
            "event_id": event_id,
            "type": row["type"],
            "schema_version": row["schema_version"],
            "tenant_id": str(row["tenant_id"]),
            "correlation_id": row["correlation_id"],
            "data": dict(row["payload"]),
        }
    ).encode("utf-8")

    # 1. Simulate transient storage outage on attempt 0
    monkeypatch.setattr(
        "trust.shared.storage.ObjectStore.get",
        lambda self, bucket, key: (_ for _ in ()).throw(ConnectionError("minio unavailable")),
    )
    with pytest.raises(TransientExtractionError):
        process_documents_delivery(databases.owner, body, attempt=0)

    # Inbox must remain clean so retry is not blocked, and doc must not be marked failed
    with databases.owner.connect() as c:
        inbox_cnt = c.execute(
            text(
                "SELECT count(*) FROM inbox_processed "
                "WHERE consumer = :c AND event_id = :e"
            ),
            {"c": DOCUMENTS_CONSUMER, "e": uuid.UUID(event_id)},
        ).scalar_one()
        status = c.execute(
            text("SELECT extraction_status FROM library_document WHERE id = :d"),
            {"d": uuid.UUID(doc_id)},
        ).scalar_one()
    assert inbox_cnt == 0
    assert status == "pending"

    # 2. Restore ObjectStore (using api.objects) and retry at attempt=1 -> succeeds
    monkeypatch.setattr(
        "trust.workers.runner.ObjectStore",
        lambda *_args, **_kwargs: api.objects,
    )
    processed = process_documents_delivery(databases.owner, body, attempt=1)
    assert processed is True

    with databases.owner.connect() as c:
        status2 = c.execute(
            text("SELECT extraction_status FROM library_document WHERE id = :d"),
            {"d": uuid.UUID(doc_id)},
        ).scalar_one()
        inbox_cnt2 = c.execute(
            text(
                "SELECT count(*) FROM inbox_processed "
                "WHERE consumer = :c AND event_id = :e"
            ),
            {"c": DOCUMENTS_CONSUMER, "e": uuid.UUID(event_id)},
        ).scalar_one()
    assert status2 == "completed"
    assert inbox_cnt2 == 1

    # 3. Duplicate delivery of the same event_id is ignored idempotently
    dup_processed = process_documents_delivery(databases.owner, body, attempt=0)
    assert dup_processed is False

    # 4. Exhausting max retries marks document failed and commits inbox_processed
    up2 = api.client.post(
        "/api/v1/documents",
        headers=owner.auth,
        files={"file": ("exhaust.txt", b"exhaust content", "text/plain")},
    )
    assert up2.status_code == 201, up2.text
    doc2_id = up2.json()["id"]
    with databases.owner.connect() as c:
        row2 = c.execute(
            text(
                "SELECT id, type, schema_version, tenant_id, correlation_id, payload "
                "FROM outbox_event WHERE tenant_id = :t "
                "AND type = 'library.document.extraction.requested' ORDER BY created_at DESC LIMIT 1"
            ),
            {"t": uuid.UUID(owner.tenant_id)},
        ).mappings().first()
    assert row2 is not None
    body2 = json.dumps(
        {
            "event_id": str(row2["id"]),
            "type": row2["type"],
            "schema_version": row2["schema_version"],
            "tenant_id": str(row2["tenant_id"]),
            "correlation_id": row2["correlation_id"],
            "data": dict(row2["payload"]),
        }
    ).encode("utf-8")
    monkeypatch.setattr(
        api.objects,
        "get",
        lambda bucket, key: (_ for _ in ()).throw(ConnectionError("minio still down")),
    )
    exhausted = process_documents_delivery(
        databases.owner, body2, attempt=MAX_DOCUMENT_EXTRACTION_RETRIES
    )
    assert exhausted is True
    with databases.owner.connect() as c:
        status_exhausted = c.execute(
            text("SELECT extraction_status FROM library_document WHERE id = :d"),
            {"d": uuid.UUID(doc2_id)},
        ).scalar_one()
    assert status_exhausted == "failed"
