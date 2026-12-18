"""Contract signature handoff, verified webhook callbacks, evidence, and obligations."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select

from trust.modules.contracts._common import (
    InvalidTransition,
    audit_event,
    check_perm,
    emit_event,
    is_external,
    now_utc,
    scope_contract,
)
from trust.modules.contracts.documents import build_pdf_bytes
from trust.modules.contracts.models import (
    Contract,
    ContractObligation,
    ContractParty,
    ContractVersion,
    SignatureRequest,
)
from trust.modules.contracts.service import obligation_reminder_recipients, send_reminder_mail
from trust.modules.contracts.signature import (
    SandboxSignatureAdapter,
    SignatureProvider,
    sign_webhook_payload,
)
from trust.platform.audit.service import record_tenant_event
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.tenancy.models import Tenant
from trust.shared.db import tenant_session, unscoped_session
from trust.shared.errors import Forbidden, NotFound, ValidationFailed
from trust.shared.outbox import EventEnvelope, consume_idempotent
from trust.shared.storage import tenant_key

SIGNATURE_PROVIDER: SignatureProvider = SandboxSignatureAdapter()


# --------------------------------------------------------------- signatures


def send_for_signature(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    signers: list[dict[str, str]] | None = None,
    *,
    signing_order: str = "parallel",
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.send_for_signature")
    if signing_order not in ("parallel", "sequential"):
        raise ValidationFailed("signing_order must be parallel or sequential")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        if c.status != "approved":
            raise InvalidTransition("only approved contracts can be sent for signature")
        if c.vendor_status_flag != "active":
            raise ValidationFailed("vendor is not active", code="VENDOR_NOT_ACTIVE")
        assert c.current_version_id is not None
        ver = s.get(ContractVersion, c.current_version_id)
        if ver is None or not ver.frozen:
            raise InvalidTransition("contract version must be approved and frozen")

        resolved_signers: list[dict[str, Any]] = []
        if signers:
            for idx, item in enumerate(signers, start=1):
                resolved_signers.append(
                    {
                        "name": item["name"].strip(),
                        "email": item["email"].strip().lower(),
                        "role": item.get("role", "signer"),
                        "order": idx,
                        "status": "pending",
                        "signed_at": None,
                    }
                )
        else:
            parties = s.execute(
                select(ContractParty).where(ContractParty.contract_id == c.id)
            ).scalars()
            for idx, pt in enumerate(parties, start=1):
                if pt.email:
                    resolved_signers.append(
                        {
                            "name": pt.name,
                            "email": pt.email.lower(),
                            "role": pt.role_label or pt.party_kind,
                            "order": idx,
                            "status": "pending",
                            "signed_at": None,
                        }
                    )
        if not resolved_signers:
            raise ValidationFailed("at least one signer with an email address is required")

        if ctx.settings.signature_provider == "rooman_sign" and isinstance(
            SIGNATURE_PROVIDER, SandboxSignatureAdapter
        ):
            from trust.platform.sign import service as sign_svc

            rs_env = sign_svc.create_envelope(
                ctx,
                p,
                title=f"{c.title} (v{ver.version_no})",
                signers=resolved_signers,
                source_module="contracts",
                source_entity_id=c.id,
                signing_order=signing_order,
                document_bytes=(ver.body_text or c.title).encode("utf-8"),
                session=s,
            )
            env_provider = "rooman_sign"
            env_id = str(rs_env["id"])
        else:
            env = SIGNATURE_PROVIDER.create_envelope(
                c.id, ver.version_no, c.title, resolved_signers
            )
            env_provider = env.provider
            env_id = env.provider_envelope_id
        req = SignatureRequest(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            contract_version_id=ver.id,
            provider=env_provider,
            provider_envelope_id=env_id,
            signing_order=signing_order,
            status="pending",
            signers=resolved_signers,
            initiated_by=p.user_id,
        )
        s.add(req)
        c.status = "out_for_signature"
        c.updated_at = now_utc()
        s.flush()

        audit_event(
            s,
            p,
            "contract.signature_requested",
            "contract",
            c.id,
            {"provider": env_provider, "envelope_id": env_id},
        )
        emit_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "contract.signature.requested",
            {
                "contract_id": str(c.id),
                "version_no": ver.version_no,
                "provider_ref": env_id,
            },
        )
        import logging

        from trust.platform.identity.mailer import Email

        _log = logging.getLogger("trust.contracts")
        for sg in resolved_signers:
            if sg.get("email"):
                try:
                    ctx.mailer.send(
                        Email(
                            to=sg["email"],
                            subject=f"Signature requested: {c.title}",
                            body=(
                                f"Hello {sg['name']},\n\n"
                                f"You have been requested to sign '{c.title}' (v{ver.version_no}).\n"
                                f"Envelope ID: {env_id}\n"
                                f"{'Please sign in the order provided.' if signing_order == 'sequential' else ''}"
                            ),
                        )
                    )
                except Exception:  # noqa: BLE001 - mailer failure should not abort signature creation
                    _log.warning("signature notification email failed", exc_info=True)
        return {
            "id": str(req.id),
            "contract_id": str(c.id),
            "provider": req.provider,
            "provider_envelope_id": req.provider_envelope_id,
            "signing_order": req.signing_order,
            "status": req.status,
            "signers": req.signers,
            "contract_status": c.status,
        }


def process_signature_webhook(
    ctx: PlatformContext,
    provider: str,
    payload_bytes: bytes,
    signature_header: str,
    timestamp_header: str,
    correlation_id: str,
) -> dict[str, Any]:
    if provider != SIGNATURE_PROVIDER.provider_name:
        raise NotFound("unknown signature provider")

    wh = SIGNATURE_PROVIDER.verify_webhook(
        payload_bytes,
        signature_header,
        timestamp_header,
        ctx.settings.signature_webhook_secret.get_secret_value(),
        ctx.settings.signature_webhook_max_age_seconds,
    )
    raw = json.loads(payload_bytes.decode("utf-8"))
    tenant_raw = raw.get("tenant_id")
    if not tenant_raw:
        raise ValidationFailed("signed webhook payload must include tenant_id")
    try:
        tenant_id = uuid.UUID(str(tenant_raw))
    except ValueError as exc:
        raise ValidationFailed("invalid tenant_id") from exc

    with unscoped_session(ctx.engine) as us:
        t = us.get(Tenant, tenant_id)
        if t is None or t.status != "active":
            raise NotFound("tenant not found")

    delivery_uuid = uuid.uuid5(uuid.NAMESPACE_URL, f"sig:{provider}:{wh.delivery_id}")
    env = EventEnvelope(
        event_id=delivery_uuid,
        type=f"signature.{wh.event_type}",
        schema_version=1,
        tenant_id=tenant_id,
        payload=raw,
        correlation_id=correlation_id,
    )

    result_status: dict[str, Any] = {"status": "duplicate", "envelope_id": wh.envelope_id}

    def _apply(s: Any, _ev: EventEnvelope) -> None:
        nonlocal result_status
        req = s.execute(
            select(SignatureRequest).where(
                SignatureRequest.provider == provider,
                SignatureRequest.provider_envelope_id == wh.envelope_id,
            )
        ).scalar_one_or_none()
        if req is None:
            raise NotFound("signature envelope not found")
        c = s.get(Contract, req.contract_id)
        ver = s.get(ContractVersion, req.contract_version_id)
        assert c is not None and ver is not None
        if c.status not in ("out_for_signature", "partially_signed"):
            raise InvalidTransition(f"cannot apply signature event in contract state {c.status}")

        now = now_utc()
        signers = [dict(item) for item in req.signers]
        if wh.event_type == "signer.signed":
            if req.signing_order == "sequential" and wh.signer_email:
                target = wh.signer_email.lower()
                for item in signers:
                    if item["email"].lower() == target:
                        break
                    if item.get("status") != "signed":
                        raise InvalidTransition(
                            "signers must sign in sequential order",
                            code="SIGNER_ORDER_VIOLATION",
                        )
            matched = False
            for item in signers:
                if wh.signer_email and item.get("email") == wh.signer_email:
                    item["status"] = "signed"
                    item["signed_at"] = now.isoformat()
                    matched = True
                    break
            if not matched:
                for item in signers:
                    if item.get("status") != "signed":
                        item["status"] = "signed"
                        item["signed_at"] = now.isoformat()
                        break
            req.signers = signers
            all_signed = all(item.get("status") == "signed" for item in signers)
            if not all_signed:
                req.status = "partially_signed"
                c.status = "partially_signed"
                c.updated_at = now
                record_tenant_event(
                    s,
                    tenant_id=tenant_id,
                    actor_id=None,
                    actor_kind="system",
                    action="contract.partially_signed",
                    resource_kind="contract",
                    resource_id=c.id,
                    outcome="success",
                    correlation_id=correlation_id,
                    metadata={"envelope_id": wh.envelope_id},
                )
                result_status = {
                    "status": "partially_signed",
                    "contract_status": c.status,
                    "envelope_id": wh.envelope_id,
                }
                return

        if wh.event_type in ("envelope.completed", "signer.signed"):
            for item in signers:
                if item.get("status") != "signed":
                    item["status"] = "signed"
                    item["signed_at"] = now.isoformat()
            req.signers = signers
            req.status = "completed"
            req.completed_at = now
            req.last_callback_nonce = wh.delivery_id

            evidence_bytes = SIGNATURE_PROVIDER.build_evidence_document(
                contract_id=c.id,
                version_no=ver.version_no,
                title=c.title,
                envelope_id=req.provider_envelope_id,
                signers=signers,
                completed_at=now,
            )
            key = tenant_key(tenant_id, f"sig-{req.id}")
            ctx.objects.put(ctx.objects.released, key, evidence_bytes)
            req.evidence_storage_key = key
            req.evidence_sha256 = hashlib.sha256(evidence_bytes).hexdigest()

            signed_pdf = build_pdf_bytes(
                f"Executed Contract - {c.title}",
                [
                    f"Envelope: {req.provider_envelope_id}",
                    f"Completed: {now.isoformat()}",
                    f"Evidence SHA-256: {req.evidence_sha256}",
                    "",
                    *ver.body_text.splitlines(),
                ],
            )
            pdf_key = tenant_key(tenant_id, f"sig-pdf-{req.id}")
            ctx.objects.put(ctx.objects.released, pdf_key, signed_pdf)
            req.signed_document_key = pdf_key

            c.status = "executed"
            c.updated_at = now
            record_tenant_event(
                s,
                tenant_id=tenant_id,
                actor_id=None,
                actor_kind="system",
                action="contract.executed",
                resource_kind="contract",
                resource_id=c.id,
                outcome="success",
                correlation_id=correlation_id,
                metadata={
                    "provider": provider,
                    "envelope_id": wh.envelope_id,
                    "evidence_sha256": req.evidence_sha256,
                },
            )
            emit_event(
                s,
                tenant_id,
                correlation_id,
                "contract.signature.completed",
                {"contract_id": str(c.id), "provider_ref": wh.envelope_id},
            )
            result_status = {
                "status": "completed",
                "contract_status": c.status,
                "envelope_id": wh.envelope_id,
            }
            return

        if wh.event_type == "envelope.declined":
            req.status = "declined"
            c.status = "declined"
            c.status_reason = "Declined by signatory"
        else:
            req.status = "expired"
            c.status = "approved"
            c.status_reason = "Signature envelope expired"
        req.last_callback_nonce = wh.delivery_id
        c.updated_at = now
        record_tenant_event(
            s,
            tenant_id=tenant_id,
            actor_id=None,
            actor_kind="system",
            action=f"contract.{wh.event_type.replace('.', '_')}",
            resource_kind="contract",
            resource_id=c.id,
            outcome="success",
            correlation_id=correlation_id,
            metadata={"envelope_id": wh.envelope_id},
        )
        result_status = {
            "status": req.status,
            "contract_status": c.status,
            "envelope_id": wh.envelope_id,
        }

    with tenant_session(tenant_id, ctx.engine) as s:
        consume_idempotent(s, "contracts.signature_webhook", env, _apply)
    return result_status


def trigger_sandbox_signature_event(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    event_type: str,
    signer_email: str | None = None,
) -> dict[str, Any]:
    if ctx.settings.env == "production":
        raise NotFound("not found")
    check_perm(ctx, p, "contract.send_for_signature")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        req = (
            s.execute(
                select(SignatureRequest)
                .where(SignatureRequest.contract_id == c.id)
                .order_by(SignatureRequest.initiated_at.desc())
            )
            .scalars()
            .first()
        )
        if req is None:
            raise NotFound("no signature request for contract")
        envelope_id = req.provider_envelope_id

    payload = {
        "delivery_id": uuid.uuid4().hex,
        "tenant_id": str(p.tenant_id),
        "envelope_id": envelope_id,
        "event_type": event_type,
        "signer_email": signer_email,
    }
    raw_bytes = json.dumps(payload).encode("utf-8")
    ts = int(time.time())
    sig = sign_webhook_payload(
        ctx.settings.signature_webhook_secret.get_secret_value(), ts, raw_bytes
    )
    return process_signature_webhook(ctx, "sandbox", raw_bytes, sig, str(ts), p.correlation_id)


def download_signature_evidence(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> tuple[bytes, str]:
    check_perm(ctx, p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        req = (
            s.execute(
                select(SignatureRequest)
                .where(
                    SignatureRequest.contract_id == c.id,
                    SignatureRequest.evidence_storage_key.is_not(None),
                )
                .order_by(SignatureRequest.completed_at.desc())
            )
            .scalars()
            .first()
        )
        if req is None or not req.evidence_storage_key:
            raise NotFound("signature evidence not found")
        audit_event(s, p, "contract.signature_evidence_downloaded", "contract", c.id)
        key = req.evidence_storage_key
    return ctx.objects.get(ctx.objects.released, key), f"signature-evidence-{contract_id}.txt"


# --------------------------------------------------------------- obligations


def _obligation_view(o: ContractObligation) -> dict[str, Any]:
    effective_status = "overdue" if o.status == "open" and o.due_on < date.today() else o.status
    return {
        "id": str(o.id),
        "contract_id": str(o.contract_id),
        "title": o.title,
        "description": o.description,
        "owner_id": str(o.owner_id),
        "due_on": o.due_on.isoformat(),
        "recurrence": o.recurrence,
        "status": effective_status,
        "evidence_note": o.evidence_note,
        "completed_at": o.completed_at.isoformat() if o.completed_at else None,
        "reminder_sent_at": o.reminder_sent_at.isoformat() if o.reminder_sent_at else None,
    }


def list_obligations(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "contract.read")
    if is_external(p):
        raise Forbidden("not available to vendor accounts")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        rows = s.execute(
            select(ContractObligation)
            .where(ContractObligation.contract_id == c.id)
            .order_by(ContractObligation.due_on)
        ).scalars()
        return [_obligation_view(o) for o in rows]


def get_obligation(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    obligation_id: uuid.UUID,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        ob = s.get(ContractObligation, obligation_id)
        if ob is None or ob.contract_id != c.id:
            raise NotFound("obligation not found")
        return _obligation_view(ob)


def create_obligation(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    *,
    title: str,
    description: str | None,
    due_on: date,
    recurrence: str = "once",
    owner_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if recurrence not in ("once", "monthly", "quarterly", "annual"):
        raise ValidationFailed("recurrence must be once, monthly, quarterly or annual")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        ob = ContractObligation(
            tenant_id=p.tenant_id,
            contract_id=c.id,
            title=title.strip(),
            description=description.strip() if description else None,
            owner_id=owner_id or p.user_id,
            due_on=due_on,
            recurrence=recurrence,
        )
        s.add(ob)
        s.flush()
        audit_event(s, p, "contract.obligation_created", "contract_obligation", ob.id)
        return _obligation_view(ob)


def update_obligation(
    ctx: PlatformContext,
    p: Principal,
    contract_id: uuid.UUID,
    obligation_id: uuid.UUID,
    *,
    status: str,
    evidence_note: str | None,
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    if status not in ("completed", "waived"):
        raise ValidationFailed("status must be completed or waived")
    if not (evidence_note and evidence_note.strip()):
        raise ValidationFailed("evidence_note is required")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        scope_contract(s, p, contract_id)
        ob = s.get(ContractObligation, obligation_id)
        if ob is None or ob.contract_id != contract_id:
            raise NotFound("obligation not found")
        if ob.status in ("completed", "waived"):
            raise InvalidTransition("obligation is already closed")
        ob.status = status
        ob.evidence_note = evidence_note.strip()
        ob.completed_by = p.user_id
        ob.completed_at = now_utc()
        if (
            status == "completed"
            and ob.recurrence in ("monthly", "quarterly", "annual")
            and ob.next_occurrence_id is None
        ):
            delta_days = {"monthly": 30, "quarterly": 91, "annual": 365}[ob.recurrence]
            nxt = ContractObligation(
                tenant_id=ob.tenant_id,
                contract_id=ob.contract_id,
                title=ob.title,
                description=ob.description,
                owner_id=ob.owner_id,
                due_on=ob.due_on + timedelta(days=delta_days),
                recurrence=ob.recurrence,
            )
            s.add(nxt)
            s.flush()
            ob.next_occurrence_id = nxt.id
        ob.updated_at = now_utc()
        audit_event(s, p, f"contract.obligation_{status}", "contract_obligation", ob.id)
        return _obligation_view(ob)


def send_obligation_reminder(
    ctx: PlatformContext, p: Principal, contract_id: uuid.UUID, obligation_id: uuid.UUID
) -> dict[str, Any]:
    check_perm(ctx, p, "contract.edit")
    recipients: list[str] = []
    subject = ""
    body = ""
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        c = scope_contract(s, p, contract_id)
        ob = s.get(ContractObligation, obligation_id)
        if ob is None or ob.contract_id != contract_id:
            raise NotFound("obligation not found")
        if ob.status != "open":
            raise InvalidTransition("reminders can only be sent for open obligations")
        ob.reminder_sent_at = now_utc()
        recipients = obligation_reminder_recipients(s, ob.owner_id)
        subject = f"Contract obligation due {ob.due_on.isoformat()}: {ob.title}"
        body = f"Contract '{c.title}' has an open obligation due on {ob.due_on.isoformat()}.\n"
        audit_event(s, p, "contract.obligation_reminder_sent", "contract_obligation", ob.id)
        view = _obligation_view(ob)
    send_reminder_mail(ctx, recipients, subject, body)
    return view
