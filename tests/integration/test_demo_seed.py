"""Integration tests for idempotent, tenant-isolated SME demo data seeding."""

from __future__ import annotations

import dataclasses
import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, select

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.seed_demo_data import DEMO_TENANTS, seed_demo_data  # noqa: E402

from trust.modules.contracts.models import Contract, ContractTemplate  # noqa: E402
from trust.modules.documents.models import LibraryDocument  # noqa: E402
from trust.modules.forms.models import Form, FormSubmission  # noqa: E402
from trust.modules.privacy_compliance.models import (  # noqa: E402
    ComplianceControl,
    DeletionAssessment,
    EvidenceItem,
    LegalHold,
    PrivacyRequest,
    ProcessingRecord,
    RetentionRule,
)
from trust.modules.trust_ai.models import AiJob, AiResult  # noqa: E402
from trust.modules.vault.models import VaultItem  # noqa: E402
from trust.modules.vendors.models import Vendor  # noqa: E402
from trust.modules.workflow.models import Workflow, WorkflowTask  # noqa: E402
from trust.platform.tenancy.models import Membership  # noqa: E402
from trust.shared.db import tenant_session  # noqa: E402

pytestmark = pytest.mark.integration


def test_seed_demo_data_refuses_production(api, monkeypatch) -> None:
    ctx = api.client.app.state.ctx
    for bad_env in ("production", "staging", ""):
        bad_settings = ctx.settings.model_copy(update={"env": bad_env})
        bad_ctx = dataclasses.replace(ctx, settings=bad_settings)
        with pytest.raises(RuntimeError, match="Refusing to insert demo data"):
            seed_demo_data(bad_ctx, password=f"DemoTest!{uuid.uuid4().hex}")

    monkeypatch.delenv("TRUST_DEMO_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="TRUST_DEMO_PASSWORD"):
        seed_demo_data(ctx)


def test_seed_demo_data_is_idempotent_and_tenant_isolated(api) -> None:
    ctx = api.client.app.state.ctx
    test_pw = f"DemoTest!{uuid.uuid4().hex}"
    first = seed_demo_data(ctx, password=test_pw)
    second = seed_demo_data(ctx, password=test_pw)

    assert len(first) == 2
    assert [r["tenant_id"] for r in first] == [r["tenant_id"] for r in second]

    t1 = uuid.UUID(first[0]["tenant_id"])
    t2 = uuid.UUID(first[1]["tenant_id"])
    assert t1 != t2

    # 1. Verify PostgreSQL RLS isolation, expanded Acme dataset, and exact idempotency
    with tenant_session(t1, ctx.engine) as s:
        acme_counts = {
            "users": s.execute(select(func.count(Membership.id))).scalar_one(),
            "vendors": s.execute(select(func.count(Vendor.id))).scalar_one(),
            "templates": s.execute(select(func.count(ContractTemplate.id))).scalar_one(),
            "contracts": s.execute(select(func.count(Contract.id))).scalar_one(),
            "forms": s.execute(select(func.count(Form.id))).scalar_one(),
            "submissions": s.execute(select(func.count(FormSubmission.id))).scalar_one(),
            "vault_items": s.execute(select(func.count(VaultItem.id))).scalar_one(),
            "library_docs": s.execute(select(func.count(LibraryDocument.id))).scalar_one(),
            "ai_jobs": s.execute(select(func.count(AiJob.id))).scalar_one(),
            "ai_results": s.execute(select(func.count(AiResult.id))).scalar_one(),
            "dsars": s.execute(select(func.count(PrivacyRequest.id))).scalar_one(),
            "controls": s.execute(select(func.count(ComplianceControl.id))).scalar_one(),
            "holds": s.execute(select(func.count(LegalHold.id))).scalar_one(),
            "retention": s.execute(select(func.count(RetentionRule.id))).scalar_one(),
            "inventory": s.execute(select(func.count(ProcessingRecord.id))).scalar_one(),
            "evidence": s.execute(select(func.count(EvidenceItem.id))).scalar_one(),
            "assessments": s.execute(select(func.count(DeletionAssessment.id))).scalar_one(),
            "workflows": s.execute(select(func.count(Workflow.id))).scalar_one(),
            "workflow_tasks": s.execute(select(func.count(WorkflowTask.id))).scalar_one(),
        }
        assert acme_counts["users"] >= 30
        assert acme_counts["vendors"] >= 40
        assert acme_counts["templates"] >= 20
        assert acme_counts["contracts"] >= 100
        assert acme_counts["forms"] >= 25
        assert acme_counts["submissions"] >= 500
        assert acme_counts["vault_items"] >= 200
        assert acme_counts["library_docs"] >= 40
        assert acme_counts["ai_jobs"] >= 100
        assert acme_counts["ai_results"] >= 20
        compliance_total = (
            acme_counts["dsars"]
            + acme_counts["controls"]
            + acme_counts["holds"]
            + acme_counts["retention"]
            + acme_counts["inventory"]
            + acme_counts["evidence"]
            + acme_counts["assessments"]
        )
        assert compliance_total >= 50
        assert acme_counts["workflows"] + acme_counts["workflow_tasks"] >= 30

        # Verify Vault encryption (ciphertext + wrapped_dek populated, no plaintext)
        sample_vault = s.execute(select(VaultItem).limit(1)).scalar_one()
        assert sample_vault.ciphertext and sample_vault.wrapped_dek and sample_vault.nonce

        # Verify cross-module contract -> vendor relationship within tenant
        acme_vendor_ids = set(s.execute(select(Vendor.id)).scalars())
        contract_vendor_ids = set(s.execute(select(Contract.vendor_id)).scalars())
        assert contract_vendor_ids.issubset(acme_vendor_ids)

    # Re-run seeder and confirm zero duplicates
    seed_demo_data(ctx, password=test_pw)
    with tenant_session(t1, ctx.engine) as s:
        assert s.execute(select(func.count(Vendor.id))).scalar_one() == acme_counts["vendors"]
        assert s.execute(select(func.count(Contract.id))).scalar_one() == acme_counts["contracts"]
        assert (
            s.execute(select(func.count(FormSubmission.id))).scalar_one()
            == acme_counts["submissions"]
        )
        assert (
            s.execute(select(func.count(VaultItem.id))).scalar_one() == acme_counts["vault_items"]
        )
        assert s.execute(select(func.count(AiJob.id))).scalar_one() == acme_counts["ai_jobs"]

    with tenant_session(t2, ctx.engine) as s:
        assert s.execute(select(func.count(Vendor.id))).scalar_one() == 1
        assert s.execute(select(Vendor.legal_name)).scalar_one() == DEMO_TENANTS[1].vendor_name
        assert s.execute(select(func.count(Contract.id))).scalar_one() == 1
        assert s.execute(select(Contract.title)).scalar_one() == DEMO_TENANTS[1].contract_title
        assert s.execute(select(func.count(VaultItem.id))).scalar_one() == 1
        assert s.execute(select(VaultItem.name)).scalar_one() == DEMO_TENANTS[1].vault_name
        assert s.execute(select(func.count(PrivacyRequest.id))).scalar_one() == 1
        assert (
            s.execute(select(PrivacyRequest.request_number)).scalar_one()
            == DEMO_TENANTS[1].dsar_number
        )

    # 2. Verify API-level tenant isolation via live login tokens
    c1 = api.new_client()
    r1 = api.login(DEMO_TENANTS[0].admin_email, test_pw, client=c1)
    assert r1.status_code == 200, r1.text
    tok1 = r1.json()["access_token"]

    c2 = api.new_client()
    r2 = api.login(DEMO_TENANTS[1].admin_email, test_pw, client=c2)
    assert r2.status_code == 200, r2.text
    tok2 = r2.json()["access_token"]

    v1 = c1.get("/api/v1/vendors", headers={"Authorization": f"Bearer {tok1}"}).json()["items"]
    v2 = c2.get("/api/v1/vendors", headers={"Authorization": f"Bearer {tok2}"}).json()["items"]
    assert len(v1) >= 40
    assert [v["legal_name"] for v in v2] == [DEMO_TENANTS[1].vendor_name]
