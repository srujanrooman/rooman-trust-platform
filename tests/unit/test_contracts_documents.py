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
    dirty = (
        '<p onclick="alert(1)">Safe</p><script>steal()</script><a href="javascript:evil()">Link</a>'
    )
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
        WebhookHttpSignatureAdapter(base_url="http://esign.invalid", api_key="k", env="production")

    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["authorization"] == "Bearer esign-secret"
        return httpx.Response(201, json={"envelope_id": "env_live_123", "status": "sent"})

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
    unconfigured = ApprovedCloudProvider(Settings(env="test", ai_allow_cloud_providers=False))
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
    provider = ApprovedCloudProvider(settings, transport=httpx.MockTransport(ai_handler))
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


# --- P0-05: parser-based allowlist sanitizer -----------------------------------------------

XSS_VECTORS = [
    "<script>alert(1)</script>",
    "<SCRIPT SRC=//evil.example/x.js></SCRIPT>",
    "<scr<script>ipt>alert(1)</scr</script>ipt>",
    "<img src=x onerror=alert(1)>",
    "<svg onload=alert(1)>",
    "<svg><script>alert(1)</script></svg>",
    "<math><mtext><style><img src=x onerror=alert(1)></style></mtext></math>",
    '<iframe src="https://evil.example"></iframe>',
    "<object data=javascript:alert(1)></object>",
    "<embed src=javascript:alert(1)>",
    '<a href="javascript:alert(1)">x</a>',
    '<a href="JaVaScRiPt:alert(1)">x</a>',
    '<a href="jav&#x09;ascript:alert(1)">x</a>',
    '<a href="&#106;avascript:alert(1)">x</a>',
    '<a href="vbscript:msgbox(1)">x</a>',
    '<a href="data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg==">x</a>',
    '<p style="background:url(javascript:alert(1))">x</p>',
    '<p style="expression(alert(1))">x</p>',
    '<form action="https://evil.example"><input name=pw></form>',
    '<base href="https://evil.example/">',
    '<meta http-equiv="refresh" content="0;url=https://evil.example">',
    '<link rel="stylesheet" href="https://evil.example/x.css">',
    "<style>@import 'https://evil.example/x.css';</style>",
    '<div onmouseover="alert(1)">x</div>',
    "<body onload=alert(1)>",
    '<a href="//evil.example/phish">x</a>',
    "<!--[if IE]><script>alert(1)</script><![endif]-->",
]


@pytest.mark.parametrize("vector", XSS_VECTORS)
def test_sanitizer_neutralizes_xss_vectors(vector: str) -> None:
    out = sanitize_rich_html(vector)
    lowered = out.lower()
    for needle in (
        "<script", "<iframe", "<object", "<embed", "<svg", "<math", "<form", "<input", "<style",
        "<link", "<meta", "<base", "<img", "javascript:", "vbscript:", "data:", "onerror",
        "onload", "onmouseover", "style=", "expression(", "//evil",
    ):  # fmt: skip
        assert needle not in lowered, f"{needle!r} survived in {out!r}"


def test_sanitizer_preserves_supported_contract_formatting() -> None:
    html = (
        "<h3>1. Term</h3><p>This <b>Agreement</b> is <i>binding</i> and <u>final</u>.</p>"
        "<ul><li>Payment</li><li>Liability</li></ul><ol><li>One</li></ol>"
        "<blockquote>Quoted</blockquote><br>"
        '<table><thead><tr><th colspan="2">Fees</th></tr></thead>'
        "<tbody><tr><td>A</td><td>B</td></tr></tbody></table>"
        '<a href="https://rooman.example/terms" title="Terms">terms</a>'
        '<a href="mailto:legal@rooman.example">mail</a>'
    )
    out = sanitize_rich_html(html)
    for fragment in (
        "<h3>1. Term</h3>", "<b>Agreement</b>", "<i>binding</i>", "<u>final</u>",
        "<ul><li>Payment</li><li>Liability</li></ul>", "<ol><li>One</li></ol>",
        "<blockquote>Quoted</blockquote>", '<th colspan="2">Fees</th>',
        "<td>A</td><td>B</td>", 'href="https://rooman.example/terms"',
        'href="mailto:legal@rooman.example"',
    ):  # fmt: skip
        assert fragment in out, fragment
    assert out.count('rel="noopener noreferrer"') == 2  # forced on every link


def test_sanitizer_is_idempotent_and_safe_on_edge_inputs() -> None:
    once = sanitize_rich_html("<p>a &amp; b &lt;c&gt;</p><script>x</script>")
    assert sanitize_rich_html(once) == once
    assert once == "<p>a &amp; b &lt;c&gt;</p>"
    assert sanitize_rich_html("") == ""
    assert sanitize_rich_html("plain text only") == "plain text only"


def test_sanitizer_caps_input_before_parsing_so_no_half_open_tag_survives() -> None:
    big = "<p>" + ("x" * 249_990) + '</p><a href="javascript:alert(1)">tail</a>' * 10
    out = sanitize_rich_html(big)
    assert "javascript:" not in out
    assert out.count("<") == out.count(">")  # nothing truncated mid-tag
