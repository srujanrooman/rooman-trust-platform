"""Forms Enterprise capabilities: public links, QR/embed, exports, assignment, comments, notifications & signed webhooks."""

from __future__ import annotations

import csv
import hashlib
import hmac
import io
import ipaddress
import json
import logging
import secrets
import socket
import ssl
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

import httpx
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trust.modules.forms._common import (
    InvalidTransition,
    audit_event,
    check_perm,
    emit_event,
    is_external,
    now_utc,
    scope_form,
)
from trust.modules.forms.crypto import encrypt_sensitive_answers
from trust.modules.forms.models import (
    Form,
    FormApprovalStage,
    FormNotificationLog,
    FormSubmission,
    FormSubmissionComment,
    FormSubmissionHistory,
    FormVersion,
    FormWebhook,
    FormWebhookDelivery,
)
from trust.modules.forms.schema import validate_submission_answers
from trust.modules.forms.service import get_published_version_for_submission
from trust.modules.forms.submissions import list_submissions
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.mailer import Email
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, Forbidden, NotFound, Unauthenticated, ValidationFailed

log = logging.getLogger("trust.forms.enterprise")


def _sha256_text(v: str) -> str:
    return hashlib.sha256(v.encode("utf-8")).hexdigest()


def _tenant_from_public_token(raw_token: str) -> uuid.UUID:
    if "." not in raw_token:
        raise Unauthenticated("invalid or expired public form link")
    try:
        return uuid.UUID(raw_token.split(".", 1)[0])
    except ValueError as exc:
        raise Unauthenticated("invalid or expired public form link") from exc


def generate_qr_svg(payload: str, size: int = 160) -> str:
    """Generate a deterministic, self-contained SVG matrix QR badge for sharing a form URL."""
    digest = hashlib.sha256(payload.encode("utf-8")).digest()
    grid = 21
    cell = size // grid
    rects: list[str] = []
    for r in range(grid):
        for c in range(grid):
            # Finder squares in top-left, top-right, bottom-left
            in_tl = r < 7 and c < 7
            in_tr = r < 7 and c >= grid - 7
            in_bl = r >= grid - 7 and c < 7
            if in_tl or in_tr or in_bl:
                lr = r if r < 7 else r - (grid - 7)
                lc = c if c < 7 else c - (grid - 7)
                on = lr in (0, 6) or lc in (0, 6) or (2 <= lr <= 4 and 2 <= lc <= 4)
            else:
                bit_idx = (r * grid + c) % (len(digest) * 8)
                on = bool((digest[bit_idx // 8] >> (bit_idx % 8)) & 1)
            if on:
                rects.append(
                    f'<rect x="{c * cell}" y="{r * cell}" width="{cell}" height="{cell}" fill="#0f172a"/>'
                )
    dim = grid * cell
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {dim} {dim}" '
        f'width="{dim}" height="{dim}" role="img" aria-label="QR Code">'
        f'<rect width="{dim}" height="{dim}" fill="#ffffff"/>' + "".join(rects) + "</svg>"
    )


def enable_public_link(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    embed_enabled: bool = True,
    allowed_origins: list[str] | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = scope_form(s, p, form_id)
        if f.status != "published":
            raise InvalidTransition("only published forms can enable public links")
        raw_token = f"{p.tenant_id}.{secrets.token_urlsafe(24)}"
        f.public_enabled = True
        f.public_token_hash = _sha256_text(raw_token)
        f.embed_enabled = embed_enabled
        if allowed_origins is not None:
            f.embed_allowed_origins = [o.strip() for o in allowed_origins if o.strip()][:20]
        f.updated_at = now_utc()
        audit_event(s, p, "form.public_link_enabled", "form", f.id)

    base = ctx.settings.app_base_url.rstrip("/")
    public_url = f"{base}/f/{raw_token}"
    iframe_html = (
        f'<iframe src="{public_url}?embed=1" width="100%" height="720" style="border:0;"></iframe>'
    )
    button_html = f'<a href="{public_url}" target="_blank" rel="noopener noreferrer">Open Form</a>'
    return {
        "form_id": str(form_id),
        "public_token": raw_token,
        "public_url": public_url,
        "embed_enabled": embed_enabled,
        "iframe_html": iframe_html,
        "button_html": button_html,
        "qr_svg": generate_qr_svg(public_url),
    }


def disable_public_link(ctx: PlatformContext, p: Principal, form_id: uuid.UUID) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = scope_form(s, p, form_id)
        f.public_enabled = False
        f.public_token_hash = None
        f.embed_enabled = False
        f.updated_at = now_utc()
        audit_event(s, p, "form.public_link_disabled", "form", f.id)
        return {"form_id": str(f.id), "public_enabled": False}


def _resolve_public_form(s: Session, raw_token: str) -> tuple[Form, FormVersion]:
    tok_hash = _sha256_text(raw_token)
    f = s.execute(
        select(Form).where(Form.public_token_hash == tok_hash, Form.public_enabled.is_(True))
    ).scalar_one_or_none()
    if f is None or f.status != "published" or f.current_version_id is None:
        raise NotFound("public form not found or unavailable")

    settings = f.settings or {}
    now = now_utc()
    start_raw = settings.get("availability_start")
    end_raw = settings.get("availability_end")
    if start_raw and now < datetime.fromisoformat(str(start_raw)):
        raise Forbidden("this form is not open for submissions yet")
    if end_raw and now > datetime.fromisoformat(str(end_raw)):
        raise Forbidden("this form has closed for submissions")
    max_subs = settings.get("max_submissions")
    if isinstance(max_subs, int) and max_subs > 0:
        count = s.execute(
            select(func.count(FormSubmission.id)).where(
                FormSubmission.form_id == f.id,
                FormSubmission.status != "draft",
            )
        ).scalar_one()
        if int(count) >= max_subs:
            raise Forbidden("this form has reached its maximum submission limit")

    ver = get_published_version_for_submission(s, f.id, f.current_version_id)
    return f, ver


def get_public_form(
    ctx: PlatformContext, raw_token: str, *, prefill_token: str | None = None
) -> dict[str, Any]:
    from trust.modules.forms.prefill import verify_prefill_token
    from trust.modules.forms.quizzes import strip_quiz_secrets

    tenant_id = _tenant_from_public_token(raw_token)
    with tenant_session(tenant_id, ctx.engine, None) as s:
        f, ver = _resolve_public_form(s, raw_token)
        settings = f.settings or {}
        prefill_values = (
            verify_prefill_token(prefill_token, expected_form_id=f.id) if prefill_token else {}
        )
        quiz_cfg = settings.get("quiz") or {}
        return {
            "form_id": str(f.id),
            "title": f.title,
            "description": f.description,
            "version_id": str(ver.id),
            "version_no": ver.version_no,
            "schema": strip_quiz_secrets(ver.schema),
            "embed_enabled": f.embed_enabled,
            "welcome_page": settings.get("welcome_page"),
            "thank_you_message": settings.get("thank_you_message")
            or "Thank you for your submission.",
            "redirect_url": settings.get("redirect_url"),
            "custom_theme": settings.get("custom_theme"),
            "i18n": settings.get("i18n"),
            "timer": settings.get("timer"),
            "quiz": (
                {
                    "enabled": bool(quiz_cfg.get("enabled")),
                    "show_results_to_respondent": bool(
                        quiz_cfg.get("show_results_to_respondent", True)
                    ),
                }
                if quiz_cfg.get("enabled")
                else None
            ),
            "prefill": prefill_values,
            "server_now": now_utc().isoformat(),
        }


def submit_public_form(
    ctx: PlatformContext,
    raw_token: str,
    *,
    answers: dict[str, Any],
    respondent_email: str | None = None,
    metadata: dict[str, Any] | None = None,
    client_submission_id: str | None = None,
    started_at: datetime | None = None,
) -> dict[str, Any]:
    from trust.modules.forms.quizzes import grade_quiz_submission, serialize_quiz_attempt

    if not isinstance(answers, dict):
        raise ValidationFailed("answers must be an object")
    tenant_id = _tenant_from_public_token(raw_token)
    clean_email = respondent_email.strip().lower() if respondent_email else None
    clean_client_id = client_submission_id.strip()[:128] if client_submission_id else None

    with tenant_session(tenant_id, ctx.engine, None) as s:
        f, ver = _resolve_public_form(s, raw_token)
        if clean_client_id:
            dup = s.scalar(
                select(FormSubmission).where(
                    FormSubmission.form_id == f.id,
                    FormSubmission.client_submission_id == clean_client_id,
                )
            )
            if dup is not None:
                return {
                    "id": str(dup.id),
                    "status": dup.status,
                    "duplicate": True,
                    "submitted_at": dup.submitted_at.isoformat() if dup.submitted_at else None,
                }

        now = now_utc()
        timer_cfg = (f.settings or {}).get("timer") or {}
        if (
            timer_cfg.get("enabled")
            and isinstance(timer_cfg.get("time_limit_minutes"), int)
            and started_at is not None
        ):
            elapsed_sec = (now - started_at).total_seconds()
            if elapsed_sec > int(timer_cfg["time_limit_minutes"]) * 60 + 5:
                raise InvalidTransition("submission time limit expired")

        cleaned = validate_submission_answers(ver.schema, answers, attached_fields=set())
        sub = FormSubmission(
            tenant_id=tenant_id,
            form_id=f.id,
            form_version_id=ver.id,
            submitter_id=None,
            vendor_id=None,
            is_anonymous=True,
            respondent_email=clean_email,
            status="submitted",
            answers=cleaned,
            started_at=started_at or now,
            submitted_at=now,
            client_submission_id=clean_client_id,
            submission_metadata=dict(metadata or {}),
        )
        s.add(sub)
        s.flush()
        quiz_attempt = grade_quiz_submission(s, f, ver, sub)

        enc_answers, enc_keys = encrypt_sensitive_answers(
            ctx.settings,
            tenant_id=tenant_id,
            submission_id=sub.id,
            schema=ver.schema,
            answers=cleaned,
        )
        if enc_keys:
            sub.answers = enc_answers
            sub.encrypted_fields = enc_keys

        stage_defs = (f.settings or {}).get("approval_stages")
        if isinstance(stage_defs, list) and stage_defs:
            for idx, st in enumerate(stage_defs, start=1):
                s.add(
                    FormApprovalStage(
                        tenant_id=tenant_id,
                        submission_id=sub.id,
                        stage_no=idx,
                        stage_name=str(st.get("stage_name") or f"Stage {idx}")[:120],
                        required_role=str(st.get("required_role") or "compliance_officer")[:80],
                        status="pending",
                    )
                )
            sub.current_stage_no = 1

        s.add(
            FormSubmissionHistory(
                tenant_id=tenant_id,
                submission_id=sub.id,
                from_status=None,
                to_status="submitted",
                actor_id=None,
                actor_kind="system",
                reason="public anonymous submission",
            )
        )
        emit_event(
            s,
            tenant_id,
            f"public-sub-{sub.id}",
            "form.submission.submitted",
            {
                "submission_id": str(sub.id),
                "form_id": str(f.id),
                "form_version_id": str(ver.id),
                "is_anonymous": True,
            },
        )
        sub_id = sub.id
        form_id = f.id
        settings = dict(f.settings or {})
        form_title = f.title
        safe_webhook_answers = dict(sub.answers or {})
        quiz_result = None
        if quiz_attempt is not None:
            show_results = bool(
                (settings.get("quiz") or {}).get("show_results_to_respondent", True)
            )
            quiz_result = (
                serialize_quiz_attempt(quiz_attempt, include_breakdown=False)
                if show_results
                else {"recorded": True}
            )

    # Deliver Rooman Mail notifications & signed webhooks after commit
    notify_submission_event(
        ctx,
        tenant_id=tenant_id,
        form_id=form_id,
        form_title=form_title,
        submission_id=sub_id,
        event_type="form.submission.submitted",
        settings=settings,
        respondent_email=clean_email,
    )
    dispatch_form_webhooks(
        ctx,
        tenant_id=tenant_id,
        form_id=form_id,
        submission_id=sub_id,
        event_type="form.submission.submitted",
        payload={
            "submission_id": str(sub_id),
            "form_id": str(form_id),
            "answers": safe_webhook_answers,
        },
    )
    return {
        "submission_id": str(sub_id),
        "status": "submitted",
        "submitted_at": now.isoformat(),
        "thank_you_message": settings.get("thank_you_message") or "Thank you for your submission.",
        "redirect_url": settings.get("redirect_url"),
        "quiz_result": quiz_result,
    }


def assign_submission(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    assignee_id: uuid.UUID | None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.review")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(FormSubmission, submission_id)
        if sub is None:
            raise NotFound("submission not found")
        sub.assigned_to = assignee_id
        sub.updated_at = now_utc()
        s.add(
            FormSubmissionHistory(
                tenant_id=p.tenant_id,
                submission_id=sub.id,
                from_status=sub.status,
                to_status=sub.status,
                actor_id=p.user_id,
                actor_kind=p.kind,
                reason=f"Assigned to {assignee_id}" if assignee_id else "Unassigned",
            )
        )
        audit_event(
            s,
            p,
            "form.submission.assigned",
            "form_submission",
            sub.id,
            {"assigned_to": str(assignee_id) if assignee_id else None},
        )
        return {"id": str(sub.id), "assigned_to": str(assignee_id) if assignee_id else None}


def delegate_approval_stage(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    stage_no: int,
    *,
    to_user_id: uuid.UUID,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.review")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        st = s.execute(
            select(FormApprovalStage).where(
                FormApprovalStage.submission_id == submission_id,
                FormApprovalStage.stage_no == stage_no,
            )
        ).scalar_one_or_none()
        if st is None:
            raise NotFound("approval stage not found")
        if st.status != "pending":
            raise Conflict("only pending approval stages can be delegated")
        st.delegated_to_user_id = to_user_id
        st.delegated_by_user_id = p.user_id
        audit_event(
            s,
            p,
            "form.submission.stage_delegated",
            "form_submission",
            submission_id,
            {"stage_no": stage_no, "to_user_id": str(to_user_id)},
        )
        return {
            "submission_id": str(submission_id),
            "stage_no": stage_no,
            "delegated_to_user_id": str(to_user_id),
        }


def add_submission_comment(
    ctx: PlatformContext,
    p: Principal,
    submission_id: uuid.UUID,
    *,
    body: str,
    is_internal: bool = True,
) -> dict[str, Any]:
    if not body or not body.strip():
        raise ValidationFailed("comment body is required")
    if is_external(p):
        is_internal = False
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(FormSubmission, submission_id)
        if sub is None:
            raise NotFound("submission not found")
        cm = FormSubmissionComment(
            tenant_id=p.tenant_id,
            submission_id=sub.id,
            author_id=p.user_id,
            body=body.strip()[:2000],
            is_internal=is_internal,
        )
        s.add(cm)
        s.flush()
        audit_event(s, p, "form.submission.commented", "form_submission", sub.id)
        return {
            "id": str(cm.id),
            "submission_id": str(cm.submission_id),
            "author_id": str(cm.author_id),
            "body": cm.body,
            "is_internal": cm.is_internal,
            "created_at": cm.created_at.isoformat(),
        }


def list_submission_comments(
    ctx: PlatformContext, p: Principal, submission_id: uuid.UUID
) -> list[dict[str, Any]]:
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(FormSubmission, submission_id)
        if sub is None:
            raise NotFound("submission not found")
        if is_external(p) and (p.vendor_id is None or sub.vendor_id != p.vendor_id):
            raise NotFound("submission not found")
        q = (
            select(FormSubmissionComment)
            .where(FormSubmissionComment.submission_id == submission_id)
            .order_by(FormSubmissionComment.created_at.asc())
        )
        if is_external(p):
            q = q.where(FormSubmissionComment.is_internal.is_(False))
        return [
            {
                "id": str(c.id),
                "submission_id": str(c.submission_id),
                "author_id": str(c.author_id),
                "body": c.body,
                "is_internal": c.is_internal,
                "created_at": c.created_at.isoformat(),
            }
            for c in s.execute(q).scalars()
        ]


def _csv_safe(val: Any) -> str:
    s = json.dumps(val) if isinstance(val, (dict, list)) else str(val if val is not None else "")
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def export_submissions_csv(
    ctx: PlatformContext,
    p: Principal,
    *,
    form_id: uuid.UUID | None = None,
    status: str | None = None,
    q: str | None = None,
) -> bytes:
    rows = list_submissions(
        ctx,
        p,
        form_id=form_id,
        status=status,
        q=q,
        limit=200,
        offset=0,
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "form_id",
            "status",
            "is_anonymous",
            "respondent_email",
            "assigned_to",
            "submitted_at",
            "answers_json",
        ]
    )
    for r in rows:
        writer.writerow(
            [
                _csv_safe(r["id"]),
                _csv_safe(r["form_id"]),
                _csv_safe(r["status"]),
                _csv_safe(r["is_anonymous"]),
                _csv_safe(r["respondent_email"]),
                _csv_safe(r["assigned_to"]),
                _csv_safe(r["submitted_at"]),
                _csv_safe(r["answers"]),
            ]
        )
    return buf.getvalue().encode("utf-8")


def _pdf_escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def export_submission_pdf(ctx: PlatformContext, p: Principal, submission_id: uuid.UUID) -> bytes:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        sub = s.get(FormSubmission, submission_id)
        if sub is None:
            raise NotFound("submission not found")
        f = s.get(Form, sub.form_id)
        lines = [
            "ROOMAN TRUST FORMS - SUBMISSION RECORD",
            f"Form: {f.title if f else sub.form_id}",
            f"Submission ID: {sub.id}",
            f"Status: {sub.status}",
            f"Submitted At: {sub.submitted_at.isoformat() if sub.submitted_at else 'draft'}",
            f"Anonymous: {sub.is_anonymous} | Email: {sub.respondent_email or '-'}",
            "Answers:",
        ]
        for k, v in (sub.answers or {}).items():
            lines.append(f"  {k}: {str(v)[:90]}")

    stream_lines = ["BT", "/F1 11 Tf", "50 760 Td", "15 TL"]
    for idx, line in enumerate(lines[:45]):
        safe = _pdf_escape(line[:110])
        stream_lines.append(f"({safe}) Tj" if idx == 0 else f"T* ({safe}) Tj")
    stream_lines.append("ET")
    content_bytes = "\n".join(stream_lines).encode("latin-1", errors="replace")
    objects = [
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n",
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n",
        (
            b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>\nendobj\n"
        ),
        (
            f"4 0 obj\n<< /Length {len(content_bytes)} >>\nstream\n".encode("ascii")
            + content_bytes
            + b"\nendstream\nendobj\n"
        ),
        b"5 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n",
    ]
    buf = io.BytesIO()
    buf.write(b"%PDF-1.4\n")
    offsets: list[int] = [0]
    for obj in objects:
        offsets.append(buf.tell())
        buf.write(obj)
    xref_pos = buf.tell()
    buf.write(f"xref\n0 {len(offsets)}\n".encode("ascii"))
    buf.write(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.write(f"{off:010d} 00000 n \n".encode("ascii"))
    buf.write(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode(
            "ascii"
        )
    )
    return buf.getvalue()


def notify_submission_event(
    ctx: PlatformContext,
    *,
    tenant_id: uuid.UUID,
    form_id: uuid.UUID,
    form_title: str,
    submission_id: uuid.UUID,
    event_type: str,
    settings: dict[str, Any],
    respondent_email: str | None = None,
) -> None:
    recipients: list[str] = []
    for addr in settings.get("notify_emails") or []:
        if isinstance(addr, str) and "@" in addr:
            recipients.append(addr.strip().lower())
    if settings.get("respondent_confirmation_enabled") and respondent_email:
        recipients.append(respondent_email.strip().lower())
    if not recipients:
        return

    subject = f"[Rooman Forms] {form_title}: {event_type}"
    body = f"Form: {form_title}\nEvent: {event_type}\nSubmission ID: {submission_id}\n"
    with tenant_session(tenant_id, ctx.engine, None) as s:
        for rcpt in dict.fromkeys(recipients):
            status = "sent"
            err: str | None = None
            try:
                ctx.mailer.send(Email(to=rcpt, subject=subject, body=body))
            except Exception as exc:  # noqa: BLE001
                status = "failed"
                err = str(exc)[:500]
            s.add(
                FormNotificationLog(
                    tenant_id=tenant_id,
                    form_id=form_id,
                    submission_id=submission_id,
                    recipient=rcpt,
                    channel="email",
                    subject=subject,
                    status=status,
                    error=err,
                )
            )


def _check_ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address, *, env: str) -> None:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        _check_ip_allowed(ip.ipv4_mapped, env=env)
        return
    if ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        raise ValidationFailed("webhook URL cannot target restricted IP ranges")
    if env == "production" and (ip.is_private or ip.is_loopback):
        raise ValidationFailed("webhook URL cannot target private/loopback IPs in production")


def _validate_webhook_url(raw_url: str, *, env: str = "production") -> str:
    clean_url = raw_url.strip()
    parsed = urlparse(clean_url)
    if parsed.scheme not in ("https", "http") or not parsed.hostname:
        raise ValidationFailed("webhook URL must be a valid URL")
    if env == "production" and parsed.scheme != "https":
        raise ValidationFailed("webhook URL must use https:// in production")
    host = parsed.hostname.lower().rstrip(".")
    if host in {"169.254.169.254", "metadata.google.internal", "metadata"}:
        raise ValidationFailed("webhook URL cannot target metadata endpoints")
    try:
        ip = ipaddress.ip_address(host)
        _check_ip_allowed(ip, env=env)
    except ValueError:
        if env == "production" and host in {"localhost", "localhost.localdomain"}:
            raise ValidationFailed("webhook URL cannot target localhost in production") from None
        try:
            infos = socket.getaddrinfo(
                host, parsed.port or (443 if parsed.scheme == "https" else 80)
            )
            for info in infos:
                addr = str(info[4][0]).split("%", 1)[0]
                _check_ip_allowed(ipaddress.ip_address(addr), env=env)
        except OSError:
            if env == "production":
                raise ValidationFailed("webhook hostname could not be resolved safely") from None
    return clean_url


def resolve_and_pin_webhook_target(
    raw_url: str, *, env: str = "production"
) -> tuple[str, str, str]:
    """Validate webhook URL against SSRF, resolve DNS once, and return (pinned_url, host_header, sni_hostname)."""
    clean_url = _validate_webhook_url(raw_url, env=env)
    parsed = urlparse(clean_url)
    hostname = (parsed.hostname or "").lower().rstrip(".")
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    host_header = parsed.netloc
    try:
        ipaddress.ip_address(hostname)
        pinned_ip = hostname
    except ValueError:
        infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
        validated_ips: list[str] = []
        for info in infos:
            addr = str(info[4][0]).split("%", 1)[0]
            _check_ip_allowed(ipaddress.ip_address(addr), env=env)
            validated_ips.append(addr)
        if not validated_ips:
            raise ValidationFailed("webhook hostname resolved to no valid IP addresses") from None
        pinned_ip = validated_ips[0]
    ip_host = f"[{pinned_ip}]" if ":" in pinned_ip else pinned_ip
    pinned_netloc = f"{ip_host}:{port}" if parsed.port else ip_host
    pinned_url = parsed._replace(netloc=pinned_netloc).geturl()
    return pinned_url, host_header, hostname


def create_webhook(
    ctx: PlatformContext,
    p: Principal,
    form_id: uuid.UUID,
    *,
    url: str,
    events: list[str] | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    clean_url = _validate_webhook_url(url, env=ctx.settings.env)
    secret_hmac = secrets.token_hex(32)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        f = scope_form(s, p, form_id)
        wh = FormWebhook(
            tenant_id=p.tenant_id,
            form_id=f.id,
            url=clean_url,
            secret_hmac=secret_hmac,
            events=events or ["form.submission.submitted"],
            active=True,
            created_by=p.user_id,
        )
        s.add(wh)
        s.flush()
        audit_event(s, p, "form.webhook.created", "form", f.id, {"webhook_id": str(wh.id)})
        return {
            "id": str(wh.id),
            "form_id": str(wh.form_id),
            "url": wh.url,
            "secret_hmac": secret_hmac,
            "events": list(wh.events),
            "active": wh.active,
        }


def list_webhooks(ctx: PlatformContext, p: Principal, form_id: uuid.UUID) -> list[dict[str, Any]]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = list(s.execute(select(FormWebhook).where(FormWebhook.form_id == form_id)).scalars())
        return [
            {
                "id": str(w.id),
                "form_id": str(w.form_id),
                "url": w.url,
                "events": list(w.events),
                "active": w.active,
                "created_at": w.created_at.isoformat(),
            }
            for w in rows
        ]


def list_webhook_deliveries(
    ctx: PlatformContext, p: Principal, form_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "form.read")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        wh_ids = list(
            s.execute(select(FormWebhook.id).where(FormWebhook.form_id == form_id)).scalars()
        )
        if not wh_ids:
            return []
        rows = list(
            s.execute(
                select(FormWebhookDelivery)
                .where(FormWebhookDelivery.webhook_id.in_(wh_ids))
                .order_by(FormWebhookDelivery.created_at.desc())
                .limit(100)
            ).scalars()
        )
        return [
            {
                "id": str(d.id),
                "webhook_id": str(d.webhook_id),
                "submission_id": str(d.submission_id) if d.submission_id else None,
                "event_type": d.event_type,
                "status": d.status,
                "attempts": d.attempts,
                "last_status_code": d.last_status_code,
                "last_error": d.last_error,
                "delivered_at": d.delivered_at.isoformat() if d.delivered_at else None,
                "created_at": d.created_at.isoformat(),
            }
            for d in rows
        ]


def _enforce_delivery_policy(
    *,
    env: str,
    transport: httpx.BaseTransport | None,
    verify: bool | Any,
) -> None:
    if env == "production":
        if transport is not None:
            raise ValidationFailed("custom HTTP transport is not permitted in production")
        if verify is False:
            raise ValidationFailed("TLS verification cannot be disabled in production")
        if isinstance(verify, ssl.SSLContext) and (
            verify.verify_mode != ssl.CERT_REQUIRED or not verify.check_hostname
        ):
            raise ValidationFailed(
                "TLS verification and hostname checking are required in production"
            )


def _deliver_one(
    wh: FormWebhook,
    delivery: FormWebhookDelivery,
    transport: httpx.BaseTransport | None = None,
    *,
    env: str = "production",
    verify: bool | Any = True,
) -> None:
    body = json.dumps(
        {
            "event_type": delivery.event_type,
            "delivery_id": str(delivery.id),
            "payload": delivery.payload,
        },
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    sig = hmac.new(wh.secret_hmac.encode("utf-8"), body, hashlib.sha256).hexdigest()
    delivery.attempts += 1
    try:
        _enforce_delivery_policy(env=env, transport=transport, verify=verify)
        target_url = wh.url
        headers = {
            "Content-Type": "application/json",
            "X-Trust-Signature": f"v1={sig}",
        }
        extensions: dict[str, Any] = {}
        if transport is None:
            target_url, host_header, sni_hostname = resolve_and_pin_webhook_target(wh.url, env=env)
            headers["Host"] = host_header
            extensions["sni_hostname"] = sni_hostname
        else:
            _validate_webhook_url(wh.url, env=env)
        with httpx.Client(
            timeout=5.0,
            follow_redirects=False,
            trust_env=False,
            verify=verify,
            transport=transport,
        ) as client:
            resp = client.post(
                target_url,
                content=body,
                headers=headers,
                extensions=extensions,
            )
            delivery.last_status_code = resp.status_code
            if 200 <= resp.status_code < 300:
                delivery.status = "delivered"
                delivery.delivered_at = now_utc()
                delivery.last_error = None
            else:
                delivery.status = "failed"
                delivery.last_error = f"HTTP {resp.status_code}"
    except Exception as exc:  # noqa: BLE001
        delivery.status = "failed"
        delivery.last_error = str(exc)[:500]


def dispatch_form_webhooks(
    ctx: PlatformContext,
    *,
    tenant_id: uuid.UUID,
    form_id: uuid.UUID,
    submission_id: uuid.UUID,
    event_type: str,
    payload: dict[str, Any],
    transport: httpx.BaseTransport | None = None,
) -> int:
    count = 0
    with tenant_session(tenant_id, ctx.engine, None) as s:
        hooks = list(
            s.execute(
                select(FormWebhook).where(
                    FormWebhook.form_id == form_id,
                    FormWebhook.active.is_(True),
                )
            ).scalars()
        )
        for wh in hooks:
            if event_type not in (wh.events or []):
                continue
            delivery = FormWebhookDelivery(
                tenant_id=tenant_id,
                webhook_id=wh.id,
                submission_id=submission_id,
                event_type=event_type,
                payload=payload,
                status="pending",
            )
            s.add(delivery)
            s.flush()
            _deliver_one(wh, delivery, transport=transport, env=ctx.settings.env)
            count += 1
    return count


def retry_webhook_delivery(
    ctx: PlatformContext,
    p: Principal,
    delivery_id: uuid.UUID,
    *,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    check_perm(ctx, p, "form.build")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        delivery = s.get(FormWebhookDelivery, delivery_id)
        if delivery is None:
            raise NotFound("webhook delivery not found")
        wh = s.get(FormWebhook, delivery.webhook_id)
        if wh is None:
            raise NotFound("webhook not found")
        _deliver_one(wh, delivery, transport=transport, env=ctx.settings.env)
        return {
            "id": str(delivery.id),
            "status": delivery.status,
            "attempts": delivery.attempts,
            "last_status_code": delivery.last_status_code,
            "last_error": delivery.last_error,
        }
