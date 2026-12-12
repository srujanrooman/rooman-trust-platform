"""Unit tests for Contracts Enterprise authoring, DOCX/PDF, sanitization, and validation."""

from __future__ import annotations

import io
import uuid
import zipfile

import httpx
import pytest
from trust.modules.contracts.documents import (
    DOCX_MIME,
    PREDEFINED_TEMPLATES,
    build_docx_bytes,
    build_pdf_bytes,
    extract_docx_text,
    sanitize_rich_html,
    validate_contract_document,
    validate_contract_upload,
)
from trust.modules.contracts.signature import (
    SignatureProviderUnavailable,
    WebhookHttpSignatureAdapter,
)
from trust.shared.files import UnsupportedMedia


def test_docx_roundtrip_and_macro_rejection() -> None:
    docx_bytes = build_docx_bytes(
        "Enterprise MSA",
        "Line one.\nLine two with confidentiality.",
        {"Type": "msa", "Version": "v1"},
    )
    assert validate_contract_upload(docx_bytes, 1_000_000) == DOCX_MIME
    extracted = extract_docx_text(docx_bytes)
    assert "Enterprise MSA" in extracted
    assert "Line one." in extracted
    assert "Line two with confidentiality." in extracted

    # Macro-enabled DOCX with vbaProject.bin must be rejected
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "word/document.xml",
            "<w:document><w:body><w:p><w:r><w:t>Hi</w:t></w:r></w:p></w:body></w:document>",
        )
        zf.writestr("word/vbaProject.bin", b"MZ-evil-macro")
    with pytest.raises(UnsupportedMedia, match="macro"):
        extract_docx_text(buf.getvalue())


def test_pdf_generation_and_multipage() -> None:
    lines = [f"Clause line {i}: standard commercial term." for i in range(1, 110)]
    pdf_bytes = build_pdf_bytes("Rooman Trust Contract", lines)
    assert pdf_bytes.startswith(b"%PDF-1.4\n")
    assert b"%%EOF" in pdf_bytes
    assert b"/Count 3" in pdf_bytes


def test_rich_html_sanitization_and_document_validation() -> None:
    dirty = '<p onclick="alert(1)">Safe</p><script>steal()</script><a href="javascript:evil()">Link</a>'
    clean = sanitize_rich_html(dirty)
    assert "<script>" not in clean
    assert "onclick" not in clean
    assert "javascript:" not in clean
    assert "<p>Safe</p>" in clean

    issues = validate_contract_document("{{unresolved_var}}", contract_type="nda")
    assert len(issues) == 3
    assert PREDEFINED_TEMPLATES and len(PREDEFINED_TEMPLATES) >= 4


def test_http_esign_adapter_create_envelope_and_fail_closed() -> None:
    with pytest.raises(SignatureProviderUnavailable, match="https://"):
        WebhookHttpSignatureAdapter(
            base_url="http://esign.invalid", api_key="k", env="production"
        )

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer esign-secret"
        return httpx.Response(
            201, json={"envelope_id": "env_live_123", "status": "sent"}
        )

    adapter = WebhookHttpSignatureAdapter(
        base_url="https://esign.example",
        api_key="esign-secret",
        env="production",
        transport=httpx.MockTransport(handler),
    )
    created = adapter.create_envelope(
        uuid.uuid4(),
        1,
        "MSA",
        [{"name": "Alice", "email": "alice@example.com", "role": "org"}],
    )
    assert created.provider == "http_esign"
    assert created.provider_envelope_id == "env_live_123"

    bad = WebhookHttpSignatureAdapter(
        base_url="https://esign.example",
        api_key="bad",
        env="production",
        transport=httpx.MockTransport(lambda _: httpx.Response(401)),
    )
    with pytest.raises(SignatureProviderUnavailable):
        bad.create_envelope(uuid.uuid4(), 1, "MSA", [])


def test_ai_cloud_provider_adapter_mocked_http_and_policy_guard() -> None:
    from trust.modules.trust_ai.providers import (
        ApprovedCloudProvider,
        ModelRequest,
        ProviderUnavailableError,
    )
    from trust.shared.settings import Settings

    # Fails closed when cloud AI is disabled / unconfigured
    unconfigured = ApprovedCloudProvider(
        Settings(env="test", ai_allow_cloud_providers=False)
    )
    assert not unconfigured.health().healthy
    with pytest.raises(ProviderUnavailableError):
        unconfigured.generate(
            ModelRequest(
                task_key="contract_summary",
                system_prompt="Summarize",
                user_prompt="Contract text",
                model_id="gpt-test",
            )
        )

    # Mocked HTTP /v1/chat/completions succeeds when ZDR + key + allow_cloud are enabled
    def ai_handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path == "/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer test-cloud-key"
        return httpx.Response(
            200,
            json={
                "model": "gpt-test",
                "choices": [{"message": {"content": '{"findings": []}'}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 5},
            },
        )

    settings = Settings(
        env="test",
        ai_allow_cloud_providers=True,
        ai_cloud_provider="openai",
        ai_cloud_api_key="test-cloud-key",
        ai_cloud_zdr_approved=True,
    )
    provider = ApprovedCloudProvider(
        settings, transport=httpx.MockTransport(ai_handler)
    )
    assert provider.health().healthy
    resp = provider.generate(
        ModelRequest(
            task_key="contract_summary",
            system_prompt="Summarize",
            user_prompt="Contract text",
            model_id="gpt-test",
        )
    )
    assert resp.provider_id == "cloud-openai"
    assert resp.parsed_json == {"findings": []}
