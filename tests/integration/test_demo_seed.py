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

from trust.modules.contracts.models import Contract
from trust.modules.forms.models import Form, FormSubmission
from trust.modules.privacy_compliance.models import (
    ComplianceControl,
    LegalHold,
    PrivacyRequest,
    ProcessingRecord,
    RetentionRule,
)
from trust.modules.trust_ai.models import AiJob
from trust.modules.vault.models import VaultItem
from trust.modules.vendors.models import Vendor
from trust.shared.db import tenant_session

from scripts.seed_demo_data import DEMO_TENANTS, seed_demo_data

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

    # 1. Verify PostgreSQL RLS isolation and exact counts (no duplicates after 2 runs)
    with tenant_session(t1, ctx.engine) as s:
        assert s.execute(select(func.count(Vendor.id))).scalar_one() == 1
        assert (
            s.execute(select(Vendor.legal_name)).scalar_one()
            == DEMO_TENANTS[0].vendor_name
        )
        assert s.execute(select(func.count(Contract.id))).scalar_one() == 1
        assert (
            s.execute(select(Contract.title)).scalar_one()
            == DEMO_TENANTS[0].contract_title
        )
        assert s.execute(select(func.count(Form.id))).scalar_one() == 1
        assert s.execute(select(func.count(FormSubmission.id))).scalar_one() == 1
        assert s.execute(select(func.count(VaultItem.id))).scalar_one() == 1
        assert (
            s.execute(select(VaultItem.name)).scalar_one() == DEMO_TENANTS[0].vault_name
        )
        assert s.execute(select(func.count(AiJob.id))).scalar_one() == 1
        assert s.execute(select(func.count(PrivacyRequest.id))).scalar_one() == 1
        assert s.execute(select(func.count(ComplianceControl.id))).scalar_one() == 1
        assert s.execute(select(func.count(LegalHold.id))).scalar_one() == 1
        assert s.execute(select(func.count(RetentionRule.id))).scalar_one() == 1
        assert s.execute(select(func.count(ProcessingRecord.id))).scalar_one() == 1

    with tenant_session(t2, ctx.engine) as s:
        assert s.execute(select(func.count(Vendor.id))).scalar_one() == 1
        assert (
            s.execute(select(Vendor.legal_name)).scalar_one()
            == DEMO_TENANTS[1].vendor_name
        )
        assert s.execute(select(func.count(Contract.id))).scalar_one() == 1
        assert (
            s.execute(select(Contract.title)).scalar_one()
            == DEMO_TENANTS[1].contract_title
        )
        assert s.execute(select(func.count(VaultItem.id))).scalar_one() == 1
        assert (
            s.execute(select(VaultItem.name)).scalar_one() == DEMO_TENANTS[1].vault_name
        )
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

    v1 = c1.get("/api/v1/vendors", headers={"Authorization": f"Bearer {tok1}"}).json()[
        "items"
    ]
    v2 = c2.get("/api/v1/vendors", headers={"Authorization": f"Bearer {tok2}"}).json()[
        "items"
    ]
    assert [v["legal_name"] for v in v1] == [DEMO_TENANTS[0].vendor_name]
    assert [v["legal_name"] for v in v2] == [DEMO_TENANTS[1].vendor_name]
