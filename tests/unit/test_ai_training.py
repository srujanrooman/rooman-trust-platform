"""Unit tests for AI Training Pipeline (B-09)."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from trust.modules.trust_ai import training_service as svc
from trust.modules.trust_ai.training_models import AiModelVersion, AiTrainingDataset
from trust.platform.authorization.policy import Principal
from trust.shared.errors import NotFound, ValidationFailed


def _principal() -> Principal:
    return Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"ai.job.create", "ai.job.read", "tenant.admin"}),
        is_platform_admin=False,
        correlation_id="test",
    )


def test_dataset_and_training_job_lifecycle() -> None:
    p = _principal()
    now = datetime.now(UTC)
    ds = AiTrainingDataset(
        id=uuid.uuid4(),
        tenant_id=p.tenant_id,
        name="contracts-qa-v1",
        description=None,
        source_type="curated",
        sample_count=500,
        storage_key=None,
        status="ready",
        created_by=p.user_id,
        created_at=now,
    )
    session = MagicMock()
    session.execute.return_value.scalar_one_or_none.return_value = ds

    @contextmanager
    def fake_ts(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.modules.trust_ai.training_service.tenant_session", side_effect=fake_ts),
        patch("trust.modules.trust_ai.training_service.record_tenant_event"),
    ):
        created_ds = svc.register_dataset(MagicMock(), p, name="contracts-qa-v1", sample_count=500)
        assert created_ds["name"] == "contracts-qa-v1"
        assert created_ds["sample_count"] == 500

        job = svc.create_training_job(
            MagicMock(),
            p,
            dataset_id=ds.id,
            base_model="llama3.2",
            target_model_name="rooman-contracts-lora",
            framework="lora",
        )
        assert job["status"] == "queued"
        assert job["framework"] == "lora"

        with pytest.raises(ValidationFailed):
            svc.create_training_job(
                MagicMock(),
                p,
                dataset_id=ds.id,
                base_model="llama3.2",
                target_model_name="bad",
                framework="unsupported",
            )


def test_model_deploy_and_rollback() -> None:
    p = _principal()
    now = datetime.now(UTC)
    mv = AiModelVersion(
        id=uuid.uuid4(),
        tenant_id=p.tenant_id,
        model_name="rooman-contracts-lora",
        version="1.0.0",
        training_job_id=None,
        eval_score=0.92,
        eval_report_json={"f1": 0.92},
        status="registered",
        deployed_at=None,
        created_by=p.user_id,
        created_at=now,
    )
    session = MagicMock()
    session.execute.return_value.scalar_one_or_none.return_value = mv

    @contextmanager
    def fake_ts(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.modules.trust_ai.training_service.tenant_session", side_effect=fake_ts),
        patch("trust.modules.trust_ai.training_service.record_tenant_event"),
    ):
        deployed = svc.deploy_model_version(MagicMock(), p, mv.id)
        assert deployed["status"] == "deployed"
        assert deployed["deployed_at"] is not None

        rolled = svc.rollback_model_version(MagicMock(), p, mv.id)
        assert rolled["status"] == "rolled_back"

        session.execute.return_value.scalar_one_or_none.return_value = None
        with pytest.raises(NotFound):
            svc.deploy_model_version(MagicMock(), p, mv.id)
