"""Contract document import/export (DOCX, PDF), HTML sanitization, and predefined templates."""

from __future__ import annotations

import html
import io
import re
import zipfile
from typing import Any
from xml.etree import ElementTree as ET

import nh3

from trust.shared.errors import ValidationFailed
from trust.shared.files import PayloadTooLarge, UnsupportedMedia, validate_upload

DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_MAX_DOCX_XML_BYTES = 10 * 1024 * 1024

# --- Rich-HTML sanitization policy (single trusted entry point: ``sanitize_rich_html``) -------
# Parser-based allowlist (nh3 / Rust ``ammonia``): anything not listed here is removed.
# * tags: only document-formatting elements; no script/style/iframe/object/embed/svg/math/form/img
# * attributes: ``href``/``title`` on links and ``colspan``/``rowspan`` on cells only; there is
#   deliberately no ``style``/``class``/``id`` attribute, so no CSS can be smuggled in
# * URL schemes: http, https and mailto only (``javascript:``, ``data:``, ``vbscript:`` dropped);
#   relative and protocol-relative (``//host``) URLs are denied too
_RICH_HTML_MAX_CHARS = 250_000
_RICH_HTML_TAGS = frozenset(
    {
        "a", "b", "blockquote", "br", "code", "div", "em", "h1", "h2", "h3", "h4", "h5", "h6",
        "hr", "i", "li", "mark", "ol", "p", "pre", "s", "span", "strike", "strong", "sub",
        "sup", "table", "tbody", "td", "tfoot", "th", "thead", "tr", "u", "ul",
    }
)  # fmt: skip
_RICH_HTML_ATTRIBUTES = {
    "a": {"href", "title"},
    "td": {"colspan", "rowspan"},
    "th": {"colspan", "rowspan"},
}
_RICH_HTML_URL_SCHEMES = frozenset({"http", "https", "mailto"})

PREDEFINED_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "name": "Standard Mutual NDA",
        "contract_type": "nda",
        "description": "Predefined mutual non-disclosure agreement with confidentiality and governing law placeholders.",
        "variables_schema": [
            {"key": "title", "label": "Agreement Title", "required": True},
            {"key": "start_on", "label": "Effective Date", "required": True},
            {
                "key": "governing_law",
                "label": "Governing Law",
                "required": False,
                "default": "India",
            },
            {
                "key": "confidentiality_years",
                "label": "Confidentiality Term (Years)",
                "required": False,
                "default": "3",
            },
        ],
        "body_template": (
            "MUTUAL NON-DISCLOSURE AGREEMENT\n\n"
            "Title: {{title}}\nEffective Date: {{start_on}}\n"
            "Vendor Reference: {{vendor_id}}\n\n"
            "1. Confidentiality: Each party agrees to protect Confidential Information for {{confidentiality_years}} years.\n"
            "2. Permitted Purpose: Use is restricted strictly to evaluating the commercial relationship.\n"
            "3. Governing Law: This Agreement is governed by the laws of {{governing_law}}.\n"
        ),
    },
    {
        "name": "Master Services Agreement (MSA)",
        "contract_type": "msa",
        "description": "Predefined enterprise MSA with liability cap, indemnity, SLA, and payment terms.",
        "variables_schema": [
            {"key": "title", "label": "Agreement Title", "required": True},
            {"key": "start_on", "label": "Start Date", "required": True},
            {"key": "end_on", "label": "End Date", "required": True},
            {"key": "value_amount", "label": "Contract Value", "required": False},
            {"key": "value_currency", "label": "Currency", "required": False, "default": "INR"},
            {
                "key": "payment_days",
                "label": "Payment Net Days",
                "required": False,
                "default": "30",
            },
        ],
        "body_template": (
            "MASTER SERVICES AGREEMENT\n\n"
            "Agreement: {{title}}\nTerm: {{start_on}} to {{end_on}}\n"
            "Commercial Value: {{value_amount}} {{value_currency}}\n\n"
            "1. Services & SLA: Supplier shall deliver services meeting agreed service levels.\n"
            "2. Payment Terms: Invoices are payable within {{payment_days}} days net.\n"
            "3. Confidentiality & Data Protection: Both parties shall comply with applicable privacy laws.\n"
            "4. Limitation of Liability: Aggregate liability is capped at fees paid in the preceding 12 months.\n"
            "5. Indemnification & Termination: Either party may terminate for material breach with 30 days notice.\n"
        ),
    },
    {
        "name": "Supplier Agreement",
        "contract_type": "supplier_agreement",
        "description": "Predefined vendor/supplier procurement agreement with delivery and compliance obligations.",
        "variables_schema": [
            {"key": "title", "label": "Agreement Title", "required": True},
            {"key": "start_on", "label": "Start Date", "required": True},
            {"key": "end_on", "label": "End Date", "required": True},
            {
                "key": "delivery_location",
                "label": "Delivery Location",
                "required": False,
                "default": "Bengaluru",
            },
        ],
        "body_template": (
            "SUPPLIER PROCUREMENT AGREEMENT\n\n"
            "Title: {{title}}\nTerm: {{start_on}} to {{end_on}}\n"
            "Delivery Location: {{delivery_location}}\n\n"
            "1. Scope of Supply & Delivery: Supplier shall deliver goods/services per purchase orders.\n"
            "2. Payment Terms & Invoicing: Subject to verified acceptance.\n"
            "3. Confidentiality, Liability Cap, Indemnification, and Termination apply as standard.\n"
        ),
    },
    {
        "name": "Data Processing Addendum (DPA)",
        "contract_type": "dpa",
        "description": "Predefined privacy and data protection addendum for personal data processing.",
        "variables_schema": [
            {"key": "title", "label": "Addendum Title", "required": True},
            {"key": "start_on", "label": "Effective Date", "required": True},
            {
                "key": "jurisdiction",
                "label": "Data Jurisdiction",
                "required": False,
                "default": "India / DPDP",
            },
        ],
        "body_template": (
            "DATA PROCESSING ADDENDUM\n\n"
            "Addendum: {{title}}\nEffective Date: {{start_on}}\nJurisdiction: {{jurisdiction}}\n\n"
            "1. Data Protection & Security Controls: Processor shall implement technical and organizational safeguards.\n"
            "2. Sub-processors & Breach Notification: Processor shall notify Controller within 24 hours of any breach.\n"
            "3. Confidentiality & Termination: Upon termination, Processor shall return or securely delete personal data.\n"
        ),
    },
)


def is_docx_bytes(data: bytes) -> bool:
    if not data.startswith(b"PK\x03\x04"):
        return False
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = set(zf.namelist())
            return "word/document.xml" in names
    except zipfile.BadZipFile:
        return False


def validate_contract_upload(data: bytes, max_bytes: int) -> str:
    """Validate PDF, UTF-8 text, or OOXML DOCX upload without macros."""
    if not data:
        raise ValidationFailed("file is empty")
    if len(data) > max_bytes:
        raise PayloadTooLarge(f"file exceeds {max_bytes} bytes")
    if is_docx_bytes(data):
        extract_docx_text(data)  # validates XML & macro safety
        return DOCX_MIME
    return validate_upload(data, max_bytes, allow_images=False)


def extract_docx_text(data: bytes) -> str:
    """Safely extract plain text from a `.docx` OOXML package, rejecting macros/zip-bombs."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            total_uncompressed = sum(info.file_size for info in zf.infolist())
            if total_uncompressed > _MAX_DOCX_XML_BYTES:
                raise PayloadTooLarge("DOCX uncompressed content exceeds 10 MiB limit")
            for name in zf.namelist():
                lower = name.lower()
                if "vbaproject" in lower or lower.endswith(".bin") or lower.endswith(".exe"):
                    raise UnsupportedMedia(
                        "macro-enabled or binary-embedded DOCX files are rejected"
                    )
            if "word/document.xml" not in zf.namelist():
                raise UnsupportedMedia("invalid DOCX package: missing word/document.xml")
            xml_bytes = zf.read("word/document.xml")
    except zipfile.BadZipFile as exc:
        raise UnsupportedMedia("corrupted or invalid DOCX archive") from exc

    try:
        root = ET.fromstring(xml_bytes)  # noqa: S314 - stdlib ElementTree on size-bounded local OOXML
    except ET.ParseError as exc:
        raise UnsupportedMedia("malformed DOCX document XML") from exc

    paragraphs: list[str] = []
    for p_el in root.iter():
        if p_el.tag.endswith("}p") or p_el.tag == "p":
            runs = [
                t_el.text
                for t_el in p_el.iter()
                if (t_el.tag.endswith("}t") or t_el.tag == "t") and t_el.text
            ]
            line = "".join(runs).strip()
            if line:
                paragraphs.append(line)
    return "\n\n".join(paragraphs)[:200_000]


def build_docx_bytes(title: str, body_text: str, metadata: dict[str, Any] | None = None) -> bytes:
    """Generate a valid OOXML `.docx` document in memory."""
    lines = [title, ""]
    if metadata:
        for k, v in metadata.items():
            if v is not None and str(v).strip():
                lines.append(f"{k}: {v}")
        lines.append("")
    lines.extend(body_text.splitlines() or [""])

    para_xml = []
    for line in lines:
        escaped = html.escape(line, quote=False)
        para_xml.append(f'<w:p><w:r><w:t xml:space="preserve">{escaped}</w:t></w:r></w:p>')

    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(para_xml)}<w:sectPr/></w:body>"
        "</w:document>"
    ).encode()

    content_types = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        b'<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        b'<Default Extension="xml" ContentType="application/xml"/>'
        b'<Override PartName="/word/document.xml" '
        b'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        b"</Types>"
    )

    rels = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rId1" '
        b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        b'Target="word/document.xml"/>'
        b"</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("word/document.xml", document_xml)
    return buf.getvalue()


def _pdf_escape(text: str) -> str:
    ascii_safe = text.encode("latin-1", errors="replace").decode("latin-1")
    return ascii_safe.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf_bytes(title: str, lines: list[str]) -> bytes:
    """Generate a clean, standards-compliant multi-page PDF 1.4 document in pure Python."""
    wrapped: list[str] = [title, "=" * min(len(title), 72), ""]
    for raw in lines:
        if not raw:
            wrapped.append("")
            continue
        line = raw
        while len(line) > 88:
            wrapped.append(line[:88])
            line = line[88:]
        wrapped.append(line)

    lines_per_page = 46
    pages = [
        wrapped[i : i + lines_per_page] for i in range(0, max(len(wrapped), 1), lines_per_page)
    ]

    objects: list[bytes] = []
    # 1: Catalog, 2: Pages, 3: Font
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    page_obj_nums: list[int] = []
    next_id = 4
    page_objs: list[bytes] = []
    for page_lines in pages:
        content_ops = ["BT", "/F1 10 Tf", "50 750 Td", "14 TL"]
        for idx, line in enumerate(page_lines):
            prefix = "" if idx == 0 else "T* "
            content_ops.append(f"{prefix}({_pdf_escape(line)}) Tj")
        content_ops.append("ET")
        stream = "\n".join(content_ops).encode("latin-1", errors="replace")
        content_id = next_id
        page_id = next_id + 1
        next_id += 2
        page_obj_nums.append(page_id)
        page_objs.append(
            f"{content_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        )
        page_objs.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n".encode(
                "ascii"
            )
        )

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_nums)
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>\nendobj\n".encode(
            "ascii"
        )
    )
    objects.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objects.extend(page_objs)

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return bytes(out)


def sanitize_rich_html(raw_html: str) -> str:
    """Return ``raw_html`` reduced to the contract-formatting allowlist (see policy above).

    Input is capped *before* parsing so a cut can never leave a half-open tag in the output.
    Script/style bodies are removed with their tags, comments are dropped and links are forced
    to ``rel="noopener noreferrer"``.
    """
    return nh3.clean(
        (raw_html or "")[:_RICH_HTML_MAX_CHARS],
        tags=set(_RICH_HTML_TAGS),
        attributes={k: set(v) for k, v in _RICH_HTML_ATTRIBUTES.items()},
        url_schemes=set(_RICH_HTML_URL_SCHEMES),
        link_rel="noopener noreferrer",
        url_relative="deny",
        strip_comments=True,
    )


def validate_contract_document(body_text: str, *, contract_type: str | None = None) -> list[str]:
    """Return structural validation warnings/errors for a contract body."""
    issues: list[str] = []
    stripped = (body_text or "").strip()
    if len(stripped) < 20:
        issues.append("Contract body text should contain at least 20 characters.")
    if "{{" in stripped and "}}" in stripped:
        unresolved = re.findall(r"\{\{([a-zA-Z0-9_]+)\}\}", stripped)
        if unresolved:
            issues.append(f"Unresolved template placeholders: {', '.join(sorted(set(unresolved)))}")
    if contract_type == "nda" and "confidential" not in stripped.lower():
        issues.append("NDA should include confidentiality obligations.")
    return issues
