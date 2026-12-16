"""Step 18.3 integration tests: Documents extraction, FTS retrieval, live authZ, hash checks & invalidation."""

from __future__ import annotations

import hashlib
import uuid

import pytest
from sqlalchemy import text
from tests.integration.conftest import Api

from trust.modules.documents.access import MultiModuleDocumentAccessPort
from trust.modules.documents.events import handle_invalidation_event
from trust.modules.documents.service import (
    DocumentsRetrievalAdapter,
    extract_and_index_document,
    invalidate_document,
    search_document_chunks,
)
from trust.modules.vendors.doc_access import authorize_and_get_vendor_document
from trust.shared.ai_ports import ActorSnapshot
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound
from trust.shared.outbox import EventEnvelope
from trust.shared.storage import tenant_key

pytestmark = pytest.mark.integration


def _make_vendor_and_released_doc(
    api: Api,
    databases,  # type: ignore[no-untyped-def]
    content: bytes = b"Tax Certificate GSTIN 29ABCDE1234F1Z5 valid until 2028-12-31.",
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, str]:
    admin = api.signup("Docs Org")
    tid = uuid.UUID(admin.tenant_id)
    uid = uuid.UUID(admin.user_id)
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "Docs Vendor Ltd",
            "country": "IN",
            "category": "it",
            "contact_name": "Docs Contact",
            "contact_email": "docs.contact@example.com",
        },
    )
    assert vr.status_code == 201, vr.text
    vid = uuid.UUID(vr.json()["id"])

    up = api.client.post(
        f"/api/v1/vendors/{vid}/documents",
        headers=admin.auth,
        data={"doc_type": "tax_registration"},
        files={"file": ("tax.txt", content, "text/plain")},
    )
    assert up.status_code == 201, up.text
    doc_id = uuid.UUID(up.json()["id"])
    sha = hashlib.sha256(content).hexdigest()
    return tid, uid, doc_id, sha


def test_extraction_idempotency_fts_and_safe_audit(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    tid, uid, doc_id, sha = _make_vendor_and_released_doc(api, databases)
    actor = ActorSnapshot(
        user_id=uid,
        tenant_id=tid,
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vendor.read"}),
    )
    access = MultiModuleDocumentAccessPort(
        {
            "vendors": lambda a, did, exp: authorize_and_get_vendor_document(
                databases.app, a, did, expected_sha256=exp
            )
        }
    )

    res1 = extract_and_index_document(databases.app, api.objects, access, actor, "vendors", doc_id)
    assert res1["reused"] is False
    assert res1["source_sha256"] == sha
    assert res1["chunk_count"] >= 1

    # Reprocessing with same hash is idempotent (reused=True)
    res2 = extract_and_index_document(databases.app, api.objects, access, actor, "vendors", doc_id)
    assert res2["reused"] is True
    assert res2["extraction_id"] == res1["extraction_id"]

    # FTS retrieval via adapter
    retriever = DocumentsRetrievalAdapter(databases.app, access)
    hits = retriever.search_chunks(actor, "vendors", doc_id, sha, query="GSTIN")
    assert len(hits) >= 1
    assert "29ABCDE1234F1Z5" in hits[0].text
    assert hits[0].page_no == 1

    # Audit log must not contain raw document text
    with databases.owner.connect() as c:
        row = c.execute(
            text(
                "SELECT action, metadata::text FROM audit_event "
                "WHERE tenant_id = :t AND action = 'document.extracted'"
            ),
            {"t": tid},
        ).one()
        assert "29ABCDE1234F1Z5" not in row[1]


def test_permissions_tenant_isolation_hash_mismatch_and_invalidation(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    tid, uid, doc_id, sha = _make_vendor_and_released_doc(api, databases)
    actor = ActorSnapshot(
        user_id=uid,
        tenant_id=tid,
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"vendor.read"}),
    )
    access = MultiModuleDocumentAccessPort(
        {
            "vendors": lambda a, did, exp: authorize_and_get_vendor_document(
                databases.app, a, did, expected_sha256=exp
            )
        }
    )
    extract_and_index_document(databases.app, api.objects, access, actor, "vendors", doc_id)

    # 1. Permission denial
    no_perm = ActorSnapshot(uid, tid, "human", "internal", None, frozenset())
    with pytest.raises(Forbidden):
        search_document_chunks(databases.app, access, no_perm, "vendors", doc_id, sha)

    # 2. External vendor scoping denial (different vendor_id)
    other_ext = ActorSnapshot(
        uid, tid, "human", "external", uuid.uuid4(), frozenset({"vendor.read"})
    )
    with pytest.raises(Forbidden):
        search_document_chunks(databases.app, access, other_ext, "vendors", doc_id, sha)

    # 3. Cross-tenant isolation (Tenant B cannot retrieve Tenant A chunks)
    tenant_b = api.signup("Other Docs Org")
    actor_b = ActorSnapshot(
        uuid.UUID(tenant_b.user_id),
        uuid.UUID(tenant_b.tenant_id),
        "human",
        "internal",
        None,
        frozenset({"vendor.read"}),
    )
    with pytest.raises(NotFound):
        search_document_chunks(databases.app, access, actor_b, "vendors", doc_id, sha)

    # 4. Source hash mismatch rejected
    with pytest.raises(Conflict):
        search_document_chunks(databases.app, access, actor, "vendors", doc_id, "0" * 64)

    # 5. Live quarantine blocks retrieval immediately EVEN BEFORE invalidation event runs
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE vendor_document SET status = 'quarantined' WHERE id = :d"),
            {"d": doc_id},
        )
    with pytest.raises(Conflict):
        search_document_chunks(databases.app, access, actor, "vendors", doc_id, sha)

    # 6. Event-driven invalidation deletes chunks and deactivates extraction
    with tenant_session(tid, databases.owner) as s:
        handle_invalidation_event(
            s,
            EventEnvelope(
                event_id=uuid.uuid4(),
                type="vendor.document.rejected",
                tenant_id=tid,
                schema_version=1,
                payload={"document_id": str(doc_id), "reason": "quarantined"},
                correlation_id="cid-inv-1",
            ),
        )
    with databases.owner.connect() as c:
        active_cnt = c.execute(
            text("SELECT count(*) FROM document_extraction WHERE tenant_id = :t AND active = true"),
            {"t": tid},
        ).scalar_one()
        chunk_cnt = c.execute(
            text("SELECT count(*) FROM document_chunk WHERE tenant_id = :t"),
            {"t": tid},
        ).scalar_one()
        assert active_cnt == 0
        assert chunk_cnt == 0

    # 7. Calling invalidate_document again is idempotent (0 rows)
    assert invalidate_document(databases.app, tid, "vendors", doc_id) == 0

    # 8. Stored object hash mismatch fails closed
    with databases.owner.begin() as c:
        c.execute(
            text("UPDATE vendor_document SET status = 'released' WHERE id = :d"), {"d": doc_id}
        )
    api.objects.put(api.objects.released, tenant_key(tid, str(doc_id)), b"tampered bytes")
    with pytest.raises(Conflict):
        extract_and_index_document(databases.app, api.objects, access, actor, "vendors", doc_id)


def test_producer_to_consumer_replacement_invalidation_and_concurrency(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    from concurrent.futures import ThreadPoolExecutor

    from trust.modules.documents.events import invalidation_subscription
    from trust.shared.outbox import dispatch_tenant_outbox

    admin = api.signup("ProdCons Org")
    tid = uuid.UUID(admin.tenant_id)
    uid = uuid.UUID(admin.user_id)
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "Replace Vendor",
            "country": "IN",
            "category": "it",
            "contact_name": "RC",
            "contact_email": "rc@example.com",
        },
    )
    assert vr.status_code == 201
    vid = uuid.UUID(vr.json()["id"])

    up1 = api.client.post(
        f"/api/v1/vendors/{vid}/documents",
        headers=admin.auth,
        data={"doc_type": "tax_registration"},
        files={"file": ("tax1.txt", b"OLD GSTIN 29OLD0000000001", "text/plain")},
    )
    assert up1.status_code == 201
    doc1_id = uuid.UUID(up1.json()["id"])

    actor = ActorSnapshot(uid, tid, "human", "internal", None, frozenset({"vendor.read"}))
    access = MultiModuleDocumentAccessPort(
        {
            "vendors": lambda a, did, exp: authorize_and_get_vendor_document(
                databases.app, a, did, expected_sha256=exp
            )
        }
    )
    res1 = extract_and_index_document(databases.app, api.objects, access, actor, "vendors", doc1_id)
    assert res1["chunk_count"] == 1

    # Upload replacement document for same checklist requirement -> emits document.invalidated for doc1
    up2 = api.client.post(
        f"/api/v1/vendors/{vid}/documents",
        headers=admin.auth,
        data={"doc_type": "tax_registration"},
        files={"file": ("tax2.txt", b"NEW GSTIN 29NEW0000000002", "text/plain")},
    )
    assert up2.status_code == 201
    doc2_id = uuid.UUID(up2.json()["id"])

    # Dispatch outbox to documents.invalidation subscriber -> doc1 extraction & chunks purged
    sub = invalidation_subscription()
    dispatched = dispatch_tenant_outbox(databases.app, tid, [sub])
    assert dispatched >= 1
    # Re-dispatch is idempotent
    assert dispatch_tenant_outbox(databases.app, tid, [sub]) == 0

    with databases.owner.connect() as c:
        active_doc1 = c.execute(
            text(
                "SELECT count(*) FROM document_extraction "
                "WHERE tenant_id = :t AND source_document_id = :d AND active = true"
            ),
            {"t": tid, "d": doc1_id},
        ).scalar_one()
        assert active_doc1 == 0

    # Concurrent extraction + invalidation on doc2 does not crash or leak storage_key
    def _extract() -> None:
        extract_and_index_document(databases.app, api.objects, access, actor, "vendors", doc2_id)

    def _invalidate() -> None:
        invalidate_document(databases.app, tid, "vendors", doc2_id, reason="concurrent-test")

    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(_extract)
        f2 = pool.submit(_invalidate)
        f1.result()
        f2.result()


def test_contracts_and_forms_producer_to_consumer_invalidation(api: Api, databases) -> None:  # type: ignore[no-untyped-def]
    from trust.modules.contracts.doc_access import authorize_and_get_contract_document
    from trust.modules.documents.events import invalidation_subscription
    from trust.shared.files import EICAR
    from trust.shared.outbox import dispatch_tenant_outbox

    admin = api.signup("Lifecycle Matrix Org")
    tid = uuid.UUID(admin.tenant_id)
    uid = uuid.UUID(admin.user_id)

    # 1. Contracts replacement emits document.invalidated -> invalidates old extraction/chunks
    vr = api.client.post(
        "/api/v1/vendors",
        headers=admin.auth,
        json={
            "legal_name": "Contract Lifecycle Vendor",
            "country": "IN",
            "category": "it",
            "contact_name": "CL",
            "contact_email": "cl@example.com",
        },
    )
    assert vr.status_code == 201
    vid = vr.json()["id"]
    with tenant_session(tid, databases.owner) as s:
        s.execute(text("UPDATE vendor SET status = 'active' WHERE id = :v"), {"v": uuid.UUID(vid)})
        s.execute(
            text(
                "INSERT INTO vendor_eligibility_cache (tenant_id, vendor_id, vendor_status, updated_at) "
                "VALUES (:t, :v, 'active', now()) "
                "ON CONFLICT (tenant_id, vendor_id) DO UPDATE SET vendor_status = 'active'"
            ),
            {"t": tid, "v": uuid.UUID(vid)},
        )

    cr = api.client.post(
        "/api/v1/contracts",
        headers=admin.auth,
        json={
            "vendor_id": vid,
            "title": "Lifecycle MSA",
            "contract_type": "msa",
            "body_text": "Confidentiality and termination terms for lifecycle testing.",
        },
    )
    assert cr.status_code == 201, cr.text
    cid = cr.json()["id"]

    up_c1 = api.client.post(
        f"/api/v1/contracts/{cid}/versions/1/documents",
        headers=admin.auth,
        files={"file": ("c1.txt", b"Contract v1 doc text for FTS.", "text/plain")},
    )
    assert up_c1.status_code == 201, up_c1.text
    c_doc1_id = uuid.UUID(up_c1.json()["document_id"])

    actor = ActorSnapshot(
        uid, tid, "human", "internal", None, frozenset({"contract.read", "form.read"})
    )
    access = MultiModuleDocumentAccessPort(
        {
            "contracts": lambda a, did, exp: authorize_and_get_contract_document(
                databases.app, a, did, expected_sha256=exp
            )
        }
    )
    ext = extract_and_index_document(
        databases.app, api.objects, access, actor, "contracts", c_doc1_id
    )
    assert ext["chunk_count"] == 1

    # Replace contract version document -> emits document.invalidated for c_doc1_id
    up_c2 = api.client.post(
        f"/api/v1/contracts/{cid}/versions/1/documents",
        headers=admin.auth,
        files={"file": ("c2.txt", b"Contract v2 replacement text.", "text/plain")},
    )
    assert up_c2.status_code == 201, up_c2.text

    sub = invalidation_subscription()
    dispatched = dispatch_tenant_outbox(databases.app, tid, [sub])
    assert dispatched >= 1
    assert dispatch_tenant_outbox(databases.app, tid, [sub]) == 0

    with databases.owner.connect() as c:
        active_c1 = c.execute(
            text(
                "SELECT count(*) FROM document_extraction "
                "WHERE tenant_id = :t AND source_document_id = :d AND active = true"
            ),
            {"t": tid, "d": c_doc1_id},
        ).scalar_one()
        assert active_c1 == 0

    # 2. Forms rejected attachment emits document.invalidated in same transaction
    fr = api.client.post(
        "/api/v1/forms",
        headers=admin.auth,
        json={
            "key": "lifecycle_form",
            "title": "Lifecycle Form",
            "audience": "internal",
            "schema": {
                "sections": [
                    {
                        "key": "s1",
                        "title": "Sec 1",
                        "fields": [
                            {"key": "doc", "label": "Doc", "type": "file", "required": False}
                        ],
                    }
                ]
            },
        },
    )
    assert fr.status_code == 201, fr.text
    fid = fr.json()["id"]
    pub = api.client.post(f"/api/v1/forms/{fid}/publish", headers=admin.auth)
    assert pub.status_code == 200
    sub_r = api.client.post(
        f"/api/v1/forms/{fid}/submissions",
        headers=admin.auth,
        json={"answers": {}},
    )
    assert sub_r.status_code == 201
    sid = sub_r.json()["id"]

    up_bad = api.client.post(
        f"/api/v1/form-submissions/{sid}/attachments",
        headers=admin.auth,
        data={"field_key": "doc"},
        files={"file": ("eicar.txt", EICAR, "text/plain")},
    )
    assert up_bad.status_code == 201, up_bad.text
    assert up_bad.json()["status"] == "rejected"

    # Dispatch outbox -> documents.invalidation consumes Forms document.invalidated idempotently
    dispatched_f = dispatch_tenant_outbox(databases.app, tid, [sub])
    assert dispatched_f >= 1
    assert dispatch_tenant_outbox(databases.app, tid, [sub]) == 0
