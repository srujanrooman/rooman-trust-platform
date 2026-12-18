"""Unit tests for Form definition PDF export."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from typing import Any
from unittest.mock import MagicMock, patch

from trust.modules.forms import enterprise
from trust.modules.forms.models import Form, FormVersion
from trust.platform.authorization.policy import Principal


def test_export_form_pdf_renders_sections_and_fields() -> None:
    p = Principal(
        user_id=uuid.uuid4(),
        tenant_id=uuid.uuid4(),
        session_id=uuid.uuid4(),
        membership_id=uuid.uuid4(),
        kind="human",
        user_kind="internal",
        vendor_id=None,
        permissions=frozenset({"form.read"}),
        is_platform_admin=False,
        correlation_id="test",
    )
    form_id = uuid.uuid4()
    form = Form(
        id=form_id,
        tenant_id=p.tenant_id,
        key="vendor_intake",
        title="Vendor Intake",
        description="Standard onboarding",
        status="draft",
    )
    ver = FormVersion(
        id=uuid.uuid4(),
        tenant_id=p.tenant_id,
        form_id=form_id,
        version_no=1,
        schema={
            "sections": [
                {
                    "key": "company",
                    "title": "Company Details",
                    "fields": [
                        {
                            "key": "legal_name",
                            "label": "Legal Name",
                            "type": "text",
                            "required": True,
                        }
                    ],
                }
            ]
        },
        created_by=p.user_id,
    )
    session = MagicMock()
    session.get.return_value = form
    session.execute.return_value.scalars.return_value.first.return_value = ver

    @contextmanager
    def fake_ts(*_a: Any, **_kw: Any) -> Any:
        yield session

    with (
        patch("trust.modules.forms.enterprise.tenant_session", side_effect=fake_ts),
        patch("trust.modules.forms.enterprise.check_perm"),
    ):
        pdf = enterprise.export_form_pdf(MagicMock(), p, form_id)

    assert pdf.startswith(b"%PDF-1.4")
    assert b"Vendor Intake" in pdf
    assert b"Company Details" in pdf
    assert b"Legal Name [text, required]" in pdf
