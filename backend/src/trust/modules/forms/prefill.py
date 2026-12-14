"""Secure dynamic prefill & field mapping for Rooman Trust Forms."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
import uuid
from base64 import urlsafe_b64decode, urlsafe_b64encode
from typing import Any

from sqlalchemy import text

from trust.modules.forms._common import check_perm, scope_form
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.models import AppUser
from trust.shared.db import tenant_session
from trust.shared.errors import NotFound, Unauthenticated, ValidationFailed


def _prefill_secret() -> bytes:
    raw = os.environ.get("TRUST_PREFILL_HMAC_SECRET", "rooman-trust-prefill-dev-key")
    return raw.encode("utf-8")


def sign_prefill_token(
    tenant_id: uuid.UUID,
    form_id: uuid.UUID,
    values: dict[str, Any],
    *,
    ttl_seconds: int = 3600,
) -> str:
    payload = {
        "tid": str(tenant_id),
        "fid": str(form_id),
        "exp": int(time.time()) + max(60, min(ttl_seconds, 86400)),
        "v": values,
    }
    encoded = urlsafe_b64encode(json.dumps(payload, separators=(",", ":")).encode("utf-8")).decode(
        "ascii"
    )
    sig = hmac.new(_prefill_secret(), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{sig}"


def verify_prefill_token(token: str, *, expected_form_id: uuid.UUID) -> dict[str, Any]:
    if "." not in token:
        raise Unauthenticated("invalid prefill token")
    encoded, sig = token.rsplit(".", 1)
    expected_sig = hmac.new(_prefill_secret(), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_sig, sig):
        raise Unauthenticated("invalid prefill token signature")
    try:
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(urlsafe_b64decode(padded.encode("ascii")).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise Unauthenticated("malformed prefill token") from exc
    if int(payload.get("exp", 0)) < int(time.time()):
        raise Unauthenticated("prefill token expired")
    if payload.get("fid") != str(expected_form_id):
        raise Unauthenticated("prefill token does not match form")
    vals = payload.get("v")
    if not isinstance(vals, dict):
        raise ValidationFailed("invalid prefill payload")
    return vals


def resolve_dynamic_prefill(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    vendor_id: uuid.UUID | None = None,
    contract_id: uuid.UUID | None = None,
    overrides: dict[str, Any] | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.submit")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as db:
        form = scope_form(db, p, form_id)
        settings = form.settings or {}
        mapping: dict[str, str] = settings.get("prefill_mapping") or {}

        sources: dict[str, Any] = {"user": {}, "vendor": {}, "contract": {}}
        user = db.get(AppUser, p.user_id)
        if user is not None:
            sources["user"] = {
                "email": user.email,
                "display_name": user.display_name,
            }

        if vendor_id is not None:
            v_row = (
                db.execute(
                    text("SELECT id, legal_name, country, status FROM vendor WHERE id = :id"),
                    {"id": vendor_id},
                )
                .mappings()
                .first()
            )
            if v_row is None:
                raise NotFound("vendor not found")
            sources["vendor"] = {
                "id": str(v_row["id"]),
                "legal_name": v_row["legal_name"],
                "country": v_row["country"],
                "status": v_row["status"],
            }

        if contract_id is not None:
            c_row = (
                db.execute(
                    text(
                        "SELECT id, title, status, contract_type, value_currency "
                        "FROM contract WHERE id = :id"
                    ),
                    {"id": contract_id},
                )
                .mappings()
                .first()
            )
            if c_row is None:
                raise NotFound("contract not found")
            sources["contract"] = {
                "id": str(c_row["id"]),
                "title": c_row["title"],
                "status": c_row["status"],
                "contract_type": c_row["contract_type"],
                "value_currency": c_row["value_currency"],
            }

        prefilled: dict[str, Any] = {}
        for field_key, source_expr in mapping.items():
            if not isinstance(source_expr, str) or "." not in source_expr:
                continue
            src_name, attr = source_expr.split(".", 1)
            src_dict = sources.get(src_name)
            if isinstance(src_dict, dict) and attr in src_dict and src_dict[attr] is not None:
                prefilled[field_key] = src_dict[attr]

        if overrides:
            for k, v in overrides.items():
                prefilled[str(k)] = v

        return prefilled
