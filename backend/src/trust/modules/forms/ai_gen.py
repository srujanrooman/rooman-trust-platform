"""AI Form Generation and PDF/Document-to-Form extraction using OllamaProvider (with deterministic dev fallback)."""

from __future__ import annotations

import io
import json
import re
import uuid
from typing import Any

import httpx
from pypdf import PdfReader

from trust.modules.forms._common import check_perm
from trust.modules.forms.schema import validate_schema
from trust.modules.forms.service import create_form
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.shared.errors import ValidationFailed

_KEY_CLEAN_RE = re.compile(r"[^a-z0-9_]+")


def _slug_key(label: str, idx: int) -> str:
    k = _KEY_CLEAN_RE.sub("_", label.strip().lower()).strip("_")
    if not k or not k[0].isalpha():
        k = f"field_{idx}"
    return k[:40]


def _deterministic_schema_from_text(text: str) -> tuple[dict[str, Any], dict[str, Any]]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    fields: list[dict[str, Any]] = []
    extracted: dict[str, Any] = {}
    used_keys: set[str] = set()

    for idx, line in enumerate(lines[:15], start=1):
        if ":" in line:
            lbl, val = line.split(":", 1)
            lbl = lbl.strip()[:80]
            val = val.strip()
        else:
            lbl, val = line[:80], ""
        if not lbl:
            continue
        key = _slug_key(lbl, idx)
        while key in used_keys:
            key = f"{key}_{idx}"[:60]
        used_keys.add(key)

        lower = lbl.lower()
        ftype = "text"
        if "email" in lower:
            ftype = "email"
        elif "phone" in lower or "mobile" in lower:
            ftype = "phone"
        elif "date" in lower:
            ftype = "date"
        elif "amount" in lower or "price" in lower or "qty" in lower or "number" in lower:
            ftype = "number"
        elif "agree" in lower or "consent" in lower:
            ftype = "boolean"
        elif "note" in lower or "description" in lower or "comment" in lower:
            ftype = "textarea"

        fields.append({"key": key, "label": lbl, "type": ftype, "required": True})
        if val:
            extracted[key] = val

    if not fields:
        fields.append({"key": "summary", "label": "Summary", "type": "textarea", "required": True})

    return {
        "sections": [{"key": "generated", "title": "Generated Fields", "fields": fields}]
    }, extracted


def generate_form_from_prompt(
    ctx: PlatformContext,
    p: Principal,
    *,
    prompt: str,
    title: str | None = None,
    create_draft: bool = False,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    if not prompt or not prompt.strip():
        raise ValidationFailed("prompt is required")

    provider_mode = "deterministic"
    proposed_schema: dict[str, Any] | None = None

    base_url = ctx.settings.ai_ollama_base_url or ctx.settings.ai_private_runtime_url
    if base_url:
        try:
            resp = httpx.post(
                f"{base_url.rstrip('/')}/api/chat",
                json={
                    "model": ctx.settings.ai_ollama_model,
                    "stream": False,
                    "format": "json",
                    "options": {"temperature": 0.1, "num_predict": 1200},
                    "messages": [
                        {
                            "role": "system",
                            "content": (
                                "Return JSON with key 'sections': list of "
                                "{key, title, fields: [{key, label, type, required}]}. "
                                "Allowed types: text, textarea, number, date, email, phone, boolean, select, radio."
                            ),
                        },
                        {"role": "user", "content": prompt.strip()[:2000]},
                    ],
                },
                timeout=float(ctx.settings.ai_provider_timeout_seconds),
            )
            if resp.status_code == 200:
                content = str(((resp.json().get("message") or {}).get("content")) or "")
                parsed = json.loads(content) if content else None
                provider_mode = "ollama"
                if isinstance(parsed, dict) and isinstance(parsed.get("sections"), list):
                    proposed_schema = validate_schema(parsed)
        except Exception:  # noqa: BLE001
            provider_mode = "deterministic"

    if proposed_schema is None:
        raw_schema, _ = _deterministic_schema_from_text(prompt)
        proposed_schema = validate_schema(raw_schema)

    form_title = (title or prompt.strip().splitlines()[0][:80]).strip() or "AI Generated Form"
    created_form: dict[str, Any] | None = None
    if create_draft:
        created_form = create_form(
            ctx,
            p,
            key=f"ai-{uuid.uuid4().hex[:10]}",
            title=form_title,
            description="Generated for human review (draft only; not auto-published).",
            category="ai_generated",
            audience="internal",
            schema=proposed_schema,
        )

    return {
        "provider_mode": provider_mode,
        "requires_human_review": True,
        "title": form_title,
        "schema": proposed_schema,
        "draft_form": created_form,
    }


def extract_form_from_document(
    ctx: PlatformContext,
    p: Principal,
    *,
    filename: str,
    content_bytes: bytes,
    create_draft: bool = False,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    if not content_bytes:
        raise ValidationFailed("uploaded document is empty")

    extracted_text = ""
    if filename.lower().endswith(".pdf") or content_bytes.startswith(b"%PDF"):
        try:
            reader = PdfReader(io.BytesIO(content_bytes))
            extracted_text = "\n".join(page.extract_text() or "" for page in reader.pages[:5])
        except Exception as exc:  # noqa: BLE001
            raise ValidationFailed("could not parse PDF document") from exc
    else:
        extracted_text = content_bytes.decode("utf-8", errors="replace")

    raw_schema, extracted_answers = _deterministic_schema_from_text(extracted_text[:4000])
    proposed_schema = validate_schema(raw_schema)
    title = filename.rsplit(".", 1)[0][:80] or "Extracted Document Form"

    created_form: dict[str, Any] | None = None
    if create_draft:
        created_form = create_form(
            ctx,
            p,
            key=f"doc-{uuid.uuid4().hex[:10]}",
            title=title,
            description="Extracted from document for human review (draft only).",
            category="document_extracted",
            audience="internal",
            schema=proposed_schema,
        )

    return {
        "requires_human_review": True,
        "title": title,
        "schema": proposed_schema,
        "extracted_answers": extracted_answers,
        "draft_form": created_form,
    }
