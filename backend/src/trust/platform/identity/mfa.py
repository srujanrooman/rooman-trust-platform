"""Enterprise MFA (TOTP RFC 6238), WebAuthn/FIDO2, recovery codes, step-up auth, and session management."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import struct
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from cryptography.hazmat.primitives.twofactor.totp import TOTP
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from trust.modules.forms.enterprise import generate_qr_svg
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.models import (
    AppUser,
    AuthChallenge,
    AuthSession,
    PlatformAuditEvent,
    UserMfaRecoveryCode,
    UserMfaTotp,
    UserWebauthnCredential,
)
from trust.platform.identity.passwords import hash_password, verify_password
from trust.shared.db import user_session
from trust.shared.errors import Forbidden, NotFound, Unauthenticated, ValidationFailed

TOTP_DIGITS = 6
TOTP_PERIOD = 30
RECOVERY_CODE_COUNT = 10
CHALLENGE_TTL_SECONDS = 300
STEP_UP_MAX_AGE_SECONDS = 300


def _now() -> datetime:
    return datetime.now(UTC)


def _mfa_aes_key(ctx: PlatformContext, user_id: uuid.UUID) -> bytes:
    seed = ctx.settings.vault_master_key.get_secret_value().encode("utf-8")
    return HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"rooman-trust-mfa-seed-v1",
        info=str(user_id).encode("utf-8"),
    ).derive(seed)


def _encrypt_totp_secret(
    ctx: PlatformContext, user_id: uuid.UUID, raw_secret: bytes
) -> tuple[bytes, bytes]:
    nonce = os.urandom(12)
    key = _mfa_aes_key(ctx, user_id)
    ct = AESGCM(key).encrypt(nonce, raw_secret, str(user_id).encode("utf-8"))
    return nonce, ct


def _decrypt_totp_secret(
    ctx: PlatformContext, user_id: uuid.UUID, nonce: bytes, ct: bytes
) -> bytes:
    key = _mfa_aes_key(ctx, user_id)
    return AESGCM(key).decrypt(nonce, ct, str(user_id).encode("utf-8"))


def _audit(
    s: Session,
    user_id: uuid.UUID,
    action: str,
    outcome: str = "success",
    meta: dict[str, Any] | None = None,
) -> None:
    s.add(
        PlatformAuditEvent(
            actor_id=user_id,
            action=action,
            outcome=outcome,
            correlation_id=f"mfa-{uuid.uuid4().hex[:12]}",
            event_metadata=meta or {},
        )
    )


def _verify_totp_code_with_window(
    secret_bytes: bytes, code: str, *, last_used_step: int | None
) -> int:
    clean = code.strip().replace(" ", "")
    if len(clean) != TOTP_DIGITS or not clean.isdigit():
        raise ValidationFailed("TOTP code must be a 6-digit number")
    now_ts = int(time.time())
    current_step = now_ts // TOTP_PERIOD
    totp = TOTP(secret_bytes, TOTP_DIGITS, hashes.SHA1(), TOTP_PERIOD)  # noqa: S303
    for delta in (-1, 0, 1):
        candidate_ts = (current_step + delta) * TOTP_PERIOD
        step = current_step + delta
        if last_used_step is not None and step <= last_used_step:
            continue
        expected = totp.generate(candidate_ts).decode("ascii")
        if secrets.compare_digest(expected, clean):
            return step
    raise Unauthenticated("invalid or already-used TOTP code")


def get_mfa_status(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    with user_session(p.user_id, ctx.engine) as s:
        totp = s.scalar(select(UserMfaTotp).where(UserMfaTotp.user_id == p.user_id))
        creds = list(
            s.scalars(
                select(UserWebauthnCredential)
                .where(UserWebauthnCredential.user_id == p.user_id)
                .order_by(UserWebauthnCredential.created_at.desc())
            ).all()
        )
        rem_codes = len(
            list(
                s.scalars(
                    select(UserMfaRecoveryCode).where(
                        UserMfaRecoveryCode.user_id == p.user_id,
                        UserMfaRecoveryCode.used_at.is_(None),
                    )
                ).all()
            )
        )
        sess = s.get(AuthSession, p.session_id)
        step_up_valid = bool(
            sess
            and sess.step_up_verified_at is not None
            and (_now() - sess.step_up_verified_at).total_seconds() <= STEP_UP_MAX_AGE_SECONDS
        )
        return {
            "totp_enabled": bool(totp and totp.enabled),
            "totp_verified": bool(totp and totp.verified),
            "recovery_codes_remaining": rem_codes,
            "step_up_valid": step_up_valid,
            "webauthn_credentials": [
                {
                    "id": str(c.id),
                    "credential_id": c.credential_id,
                    "label": c.label,
                    "alg": c.alg,
                    "sign_count": c.sign_count,
                    "transports": c.transports,
                    "created_at": c.created_at.isoformat(),
                    "last_used_at": c.last_used_at.isoformat() if c.last_used_at else None,
                }
                for c in creds
            ],
        }


def enroll_totp(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    raw_secret = os.urandom(20)
    b32_secret = base64.b32encode(raw_secret).decode("ascii").rstrip("=")
    nonce, ct = _encrypt_totp_secret(ctx, p.user_id, raw_secret)

    with user_session(p.user_id, ctx.engine) as s:
        user = s.get(AppUser, p.user_id)
        if user is None:
            raise NotFound("user not found")
        existing = s.scalar(select(UserMfaTotp).where(UserMfaTotp.user_id == p.user_id))
        if existing is None:
            s.add(
                UserMfaTotp(
                    user_id=p.user_id,
                    secret_nonce=nonce,
                    secret_ciphertext=ct,
                    enabled=False,
                    verified=False,
                )
            )
        else:
            existing.secret_nonce = nonce
            existing.secret_ciphertext = ct
            existing.enabled = False
            existing.verified = False
            existing.last_used_step = None
        _audit(s, p.user_id, "auth.mfa.totp_enrolled")
        uri = (
            f"otpauth://totp/RoomanTrust:{quote(user.email)}"
            f"?secret={b32_secret}&issuer=RoomanTrust&algorithm=SHA1&digits=6&period=30"
        )
        return {
            "secret": b32_secret,
            "otpauth_uri": uri,
            "qr_svg": generate_qr_svg(uri),
        }


def verify_and_enable_totp(ctx: PlatformContext, p: Principal, code: str) -> dict[str, Any]:
    with user_session(p.user_id, ctx.engine) as s:
        row = s.scalar(select(UserMfaTotp).where(UserMfaTotp.user_id == p.user_id))
        if row is None:
            raise ValidationFailed("enroll TOTP before verifying")
        secret_bytes = _decrypt_totp_secret(ctx, p.user_id, row.secret_nonce, row.secret_ciphertext)
        step = _verify_totp_code_with_window(secret_bytes, code, last_used_step=row.last_used_step)
        row.enabled = True
        row.verified = True
        row.verified_at = _now()
        row.last_used_step = step

        s.execute(delete(UserMfaRecoveryCode).where(UserMfaRecoveryCode.user_id == p.user_id))
        plaintext_codes: list[str] = []
        for _ in range(RECOVERY_CODE_COUNT):
            raw = f"{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}-{secrets.token_hex(2).upper()}"
            plaintext_codes.append(raw)
            s.add(UserMfaRecoveryCode(user_id=p.user_id, code_hash=hash_password(raw)))

        sess = s.get(AuthSession, p.session_id)
        if sess is not None:
            sess.step_up_verified_at = _now()
        _audit(s, p.user_id, "auth.mfa.totp_enabled")
        return {"totp_enabled": True, "recovery_codes": plaintext_codes}


def disable_totp(
    ctx: PlatformContext,
    p: Principal,
    *,
    code: str | None = None,
    password: str | None = None,
) -> dict[str, Any]:
    with user_session(p.user_id, ctx.engine) as s:
        row = s.scalar(select(UserMfaTotp).where(UserMfaTotp.user_id == p.user_id))
        if row is None or not row.enabled:
            raise ValidationFailed("TOTP is not enabled")
        verified = False
        if code:
            secret_bytes = _decrypt_totp_secret(
                ctx, p.user_id, row.secret_nonce, row.secret_ciphertext
            )
            _verify_totp_code_with_window(secret_bytes, code, last_used_step=row.last_used_step)
            verified = True
        elif password:
            user = s.get(AppUser, p.user_id)
            if user and user.password_hash and verify_password(user.password_hash, password):
                verified = True
        if not verified:
            raise Unauthenticated("valid TOTP code or current password required to disable TOTP")
        s.delete(row)
        s.execute(delete(UserMfaRecoveryCode).where(UserMfaRecoveryCode.user_id == p.user_id))
        _audit(s, p.user_id, "auth.mfa.totp_disabled")
        return {"totp_enabled": False}


def verify_user_mfa_challenge(
    s: Session,
    ctx: PlatformContext,
    user_id: uuid.UUID,
    *,
    totp_code: str | None = None,
    recovery_code: str | None = None,
) -> bool:
    """Verify TOTP or single-use recovery code for login/step-up."""
    totp_row = s.scalar(
        select(UserMfaTotp).where(UserMfaTotp.user_id == user_id, UserMfaTotp.enabled.is_(True))
    )
    if totp_row is None:
        return True
    if totp_code:
        secret_bytes = _decrypt_totp_secret(
            ctx, user_id, totp_row.secret_nonce, totp_row.secret_ciphertext
        )
        step = _verify_totp_code_with_window(
            secret_bytes, totp_code, last_used_step=totp_row.last_used_step
        )
        totp_row.last_used_step = step
        _audit(s, user_id, "auth.mfa.totp_verified")
        return True
    if recovery_code:
        clean_rc = recovery_code.strip().upper()
        codes = list(
            s.scalars(
                select(UserMfaRecoveryCode).where(
                    UserMfaRecoveryCode.user_id == user_id,
                    UserMfaRecoveryCode.used_at.is_(None),
                )
            ).all()
        )
        for rc in codes:
            if verify_password(rc.code_hash, clean_rc):
                rc.used_at = _now()
                _audit(s, user_id, "auth.mfa.recovery_code_used")
                return True
        raise Unauthenticated("invalid recovery code")
    raise Unauthenticated("MFA verification code required", code="MFA_REQUIRED")


# ------------------------------------------------------------------ WebAuthn / FIDO2


def _b64u_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64u_decode(text: str) -> bytes:
    padded = text + "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(padded.encode("ascii"))


def webauthn_register_options(
    ctx: PlatformContext, p: Principal, *, rp_id: str, origin: str
) -> dict[str, Any]:
    challenge = _b64u_encode(os.urandom(32))
    with user_session(p.user_id, ctx.engine) as s:
        user = s.get(AppUser, p.user_id)
        if user is None:
            raise NotFound("user not found")
        s.add(
            AuthChallenge(
                user_id=p.user_id,
                challenge=challenge,
                kind="webauthn_register",
                rp_id=rp_id[:255],
                origin=origin[:255],
                expires_at=_now() + timedelta(seconds=CHALLENGE_TTL_SECONDS),
            )
        )
        existing = list(
            s.scalars(
                select(UserWebauthnCredential).where(UserWebauthnCredential.user_id == p.user_id)
            ).all()
        )
        return {
            "challenge": challenge,
            "rp": {"name": "Rooman Trust", "id": rp_id},
            "user": {
                "id": _b64u_encode(p.user_id.bytes),
                "name": user.email,
                "displayName": user.display_name,
            },
            "pubKeyCredParams": [
                {"type": "public-key", "alg": -7},  # ES256
                {"type": "public-key", "alg": -257},  # RS256
            ],
            "timeout": CHALLENGE_TTL_SECONDS * 1000,
            "attestation": "none",
            "excludeCredentials": [{"type": "public-key", "id": c.credential_id} for c in existing],
        }


def webauthn_register_verify(
    ctx: PlatformContext,
    p: Principal,
    *,
    credential_id: str,
    client_data_json: str,
    public_key_pem: str,
    alg: str = "ES256",
    label: str = "Security Key",
    transports: list[str] | None = None,
) -> dict[str, Any]:
    if alg not in {"ES256", "RS256"}:
        raise ValidationFailed("unsupported WebAuthn algorithm; use ES256 or RS256")
    try:
        serialization.load_pem_public_key(public_key_pem.encode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed("invalid WebAuthn public_key_pem") from exc

    try:
        client_data = json.loads(_b64u_decode(client_data_json).decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed("malformed WebAuthn clientDataJSON") from exc

    if client_data.get("type") != "webauthn.create":
        raise ValidationFailed("WebAuthn clientDataJSON type must be webauthn.create")

    challenge_str = str(client_data.get("challenge") or "")
    origin_str = str(client_data.get("origin") or "")

    with user_session(p.user_id, ctx.engine) as s:
        ch = s.scalar(
            select(AuthChallenge).where(
                AuthChallenge.user_id == p.user_id,
                AuthChallenge.challenge == challenge_str,
                AuthChallenge.kind == "webauthn_register",
            )
        )
        if ch is None or ch.used_at is not None or ch.expires_at < _now():
            raise Unauthenticated("invalid or expired WebAuthn registration challenge")
        if origin_str and ch.origin and origin_str != ch.origin:
            raise Unauthenticated("WebAuthn origin mismatch")
        ch.used_at = _now()

        cred = UserWebauthnCredential(
            user_id=p.user_id,
            credential_id=credential_id.strip()[:512],
            public_key_pem=public_key_pem.strip(),
            alg=alg,
            sign_count=0,
            transports=transports or [],
            label=label.strip()[:120] or "Security Key",
        )
        s.add(cred)
        s.flush()
        _audit(s, p.user_id, "auth.webauthn.registered", meta={"credential_id": cred.credential_id})
        return {
            "id": str(cred.id),
            "credential_id": cred.credential_id,
            "label": cred.label,
            "alg": cred.alg,
            "created_at": cred.created_at.isoformat(),
        }


def webauthn_auth_options(
    ctx: PlatformContext, p: Principal, *, rp_id: str, origin: str
) -> dict[str, Any]:
    challenge = _b64u_encode(os.urandom(32))
    with user_session(p.user_id, ctx.engine) as s:
        creds = list(
            s.scalars(
                select(UserWebauthnCredential).where(UserWebauthnCredential.user_id == p.user_id)
            ).all()
        )
        if not creds:
            raise ValidationFailed("no WebAuthn credentials registered")
        s.add(
            AuthChallenge(
                user_id=p.user_id,
                challenge=challenge,
                kind="webauthn_auth",
                rp_id=rp_id[:255],
                origin=origin[:255],
                expires_at=_now() + timedelta(seconds=CHALLENGE_TTL_SECONDS),
            )
        )
        return {
            "challenge": challenge,
            "rpId": rp_id,
            "timeout": CHALLENGE_TTL_SECONDS * 1000,
            "userVerification": "preferred",
            "allowCredentials": [
                {"type": "public-key", "id": c.credential_id, "transports": c.transports or []}
                for c in creds
            ],
        }


def _verify_webauthn_assertion_in_session(
    s: Session,
    user_id: uuid.UUID,
    *,
    credential_id: str,
    client_data_json: str,
    authenticator_data: str,
    signature: str,
) -> UserWebauthnCredential:
    try:
        cd_bytes = _b64u_decode(client_data_json)
        cd = json.loads(cd_bytes.decode("utf-8"))
        auth_data = _b64u_decode(authenticator_data)
        sig_bytes = _b64u_decode(signature)
    except Exception as exc:  # noqa: BLE001
        raise ValidationFailed("malformed WebAuthn assertion payload") from exc

    if cd.get("type") != "webauthn.get":
        raise ValidationFailed("WebAuthn clientDataJSON type must be webauthn.get")
    if len(auth_data) < 37:
        raise ValidationFailed("authenticatorData too short")

    challenge_str = str(cd.get("challenge") or "")
    ch = s.scalar(
        select(AuthChallenge).where(
            AuthChallenge.user_id == user_id,
            AuthChallenge.challenge == challenge_str,
            AuthChallenge.kind == "webauthn_auth",
        )
    )
    if ch is None or ch.used_at is not None or ch.expires_at < _now():
        raise Unauthenticated("invalid or expired WebAuthn challenge")
    if cd.get("origin") and ch.origin and cd.get("origin") != ch.origin:
        raise Unauthenticated("WebAuthn origin mismatch")
    ch.used_at = _now()

    expected_rp_hash = hashlib.sha256(ch.rp_id.encode("utf-8")).digest()
    if not secrets.compare_digest(auth_data[:32], expected_rp_hash):
        raise Unauthenticated("WebAuthn rpIdHash mismatch")

    flags = auth_data[32]
    if (flags & 0x01) == 0:
        raise Unauthenticated("WebAuthn user-present flag missing")

    sign_count = struct.unpack(">I", auth_data[33:37])[0]
    cred = s.scalar(
        select(UserWebauthnCredential).where(
            UserWebauthnCredential.user_id == user_id,
            UserWebauthnCredential.credential_id == credential_id,
        )
    )
    if cred is None:
        raise Unauthenticated("WebAuthn credential not found for user")
    if cred.sign_count > 0 and sign_count <= cred.sign_count:
        raise Unauthenticated("WebAuthn sign_count regression detected (possible cloned key)")

    pub = serialization.load_pem_public_key(cred.public_key_pem.encode("utf-8"))
    signed_data = auth_data + hashlib.sha256(cd_bytes).digest()
    try:
        if isinstance(pub, ec.EllipticCurvePublicKey):
            pub.verify(sig_bytes, signed_data, ec.ECDSA(hashes.SHA256()))
        elif isinstance(pub, rsa.RSAPublicKey):
            pub.verify(sig_bytes, signed_data, padding.PKCS1v15(), hashes.SHA256())
        else:
            raise ValidationFailed("unsupported public key type")
    except InvalidSignature as exc:
        raise Unauthenticated("invalid WebAuthn signature") from exc

    cred.sign_count = sign_count
    cred.last_used_at = _now()
    _audit(s, user_id, "auth.webauthn.verified", meta={"credential_id": cred.credential_id})
    return cred


def webauthn_auth_verify(
    ctx: PlatformContext,
    p: Principal,
    *,
    credential_id: str,
    client_data_json: str,
    authenticator_data: str,
    signature: str,
) -> dict[str, Any]:
    with user_session(p.user_id, ctx.engine) as s:
        cred = _verify_webauthn_assertion_in_session(
            s,
            p.user_id,
            credential_id=credential_id,
            client_data_json=client_data_json,
            authenticator_data=authenticator_data,
            signature=signature,
        )
        sess = s.get(AuthSession, p.session_id)
        if sess is not None:
            sess.step_up_verified_at = _now()
        return {"verified": True, "credential_id": cred.credential_id, "step_up_valid": True}


def delete_webauthn_credential(
    ctx: PlatformContext, p: Principal, cred_id: uuid.UUID
) -> dict[str, Any]:
    with user_session(p.user_id, ctx.engine) as s:
        cred = s.scalar(
            select(UserWebauthnCredential).where(
                UserWebauthnCredential.id == cred_id,
                UserWebauthnCredential.user_id == p.user_id,
            )
        )
        if cred is None:
            raise NotFound("WebAuthn credential not found")
        s.delete(cred)
        _audit(s, p.user_id, "auth.webauthn.deleted", meta={"credential_id": cred.credential_id})
        return {"deleted": True}


# ------------------------------------------------------------------ Step-Up & Sessions


def perform_step_up(
    ctx: PlatformContext,
    p: Principal,
    *,
    password: str | None = None,
    totp_code: str | None = None,
    recovery_code: str | None = None,
    webauthn_assertion: dict[str, str] | None = None,
) -> dict[str, Any]:
    with user_session(p.user_id, ctx.engine) as s:
        sess = s.get(AuthSession, p.session_id)
        if sess is None or sess.revoked_at is not None:
            raise Unauthenticated("session is not active")

        verified = False
        if webauthn_assertion:
            _verify_webauthn_assertion_in_session(
                s,
                p.user_id,
                credential_id=webauthn_assertion["credential_id"],
                client_data_json=webauthn_assertion["client_data_json"],
                authenticator_data=webauthn_assertion["authenticator_data"],
                signature=webauthn_assertion["signature"],
            )
            verified = True
        elif totp_code or recovery_code:
            verify_user_mfa_challenge(
                s, ctx, p.user_id, totp_code=totp_code, recovery_code=recovery_code
            )
            verified = True
        elif password:
            user = s.get(AppUser, p.user_id)
            if user and user.password_hash and verify_password(user.password_hash, password):
                verified = True

        if not verified:
            raise Unauthenticated(
                "valid password, TOTP code, recovery code, or WebAuthn assertion required"
            )

        now = _now()
        sess.step_up_verified_at = now
        _audit(s, p.user_id, "auth.step_up.verified")
        return {
            "step_up_valid": True,
            "verified_at": now.isoformat(),
            "expires_at": (now + timedelta(seconds=STEP_UP_MAX_AGE_SECONDS)).isoformat(),
        }


def list_user_sessions(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    with user_session(p.user_id, ctx.engine) as s:
        rows = list(
            s.scalars(
                select(AuthSession)
                .where(AuthSession.user_id == p.user_id)
                .order_by(AuthSession.last_used_at.desc())
                .limit(50)
            ).all()
        )
        return [
            {
                "id": str(r.id),
                "tenant_id": str(r.tenant_id),
                "auth_method": r.auth_method,
                "is_current": r.id == p.session_id,
                "created_at": r.created_at.isoformat(),
                "last_used_at": r.last_used_at.isoformat(),
                "idle_expires_at": r.idle_expires_at.isoformat(),
                "revoked_at": r.revoked_at.isoformat() if r.revoked_at else None,
                "revoked_reason": r.revoked_reason,
            }
            for r in rows
        ]


def revoke_user_session(
    ctx: PlatformContext, p: Principal, session_id: uuid.UUID
) -> dict[str, Any]:
    with user_session(p.user_id, ctx.engine) as s:
        sess = s.get(AuthSession, session_id)
        if sess is None or sess.user_id != p.user_id:
            raise NotFound("session not found")
        if sess.revoked_at is None:
            sess.revoked_at = _now()
            sess.revoked_reason = "user_revoked"
            _audit(s, p.user_id, "auth.session.revoked", meta={"session_id": str(session_id)})
        return {"id": str(sess.id), "revoked": True}


def revoke_other_sessions(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    now = _now()
    count = 0
    with user_session(p.user_id, ctx.engine) as s:
        rows = list(
            s.scalars(
                select(AuthSession).where(
                    AuthSession.user_id == p.user_id,
                    AuthSession.id != p.session_id,
                    AuthSession.revoked_at.is_(None),
                )
            ).all()
        )
        for r in rows:
            r.revoked_at = now
            r.revoked_reason = "user_revoked_others"
            count += 1
        _audit(s, p.user_id, "auth.session.revoked_others", meta={"count": count})
        return {"revoked_count": count}


def user_requires_step_up(s: Session, user_id: uuid.UUID) -> bool:
    has_totp = (
        s.scalar(
            select(UserMfaTotp.id).where(
                UserMfaTotp.user_id == user_id, UserMfaTotp.enabled.is_(True)
            )
        )
        is not None
    )
    if has_totp:
        return True
    has_webauthn = (
        s.scalar(select(UserWebauthnCredential.id).where(UserWebauthnCredential.user_id == user_id))
        is not None
    )
    return has_webauthn


def require_recent_step_up_in_session(
    s: Session,
    ctx: PlatformContext,
    p: Principal,
    sess: AuthSession,
    *,
    tenant_requires_step_up: bool = False,
    totp_code: str | None = None,
    password: str | None = None,
) -> None:
    """Enforce fresh step-up authentication when MFA is enrolled or tenant requires it."""
    needs_step_up = tenant_requires_step_up or user_requires_step_up(s, p.user_id)
    if not needs_step_up:
        return

    now = _now()
    if (
        sess.step_up_verified_at is not None
        and (now - sess.step_up_verified_at).total_seconds() <= STEP_UP_MAX_AGE_SECONDS
    ):
        return

    if totp_code:
        verify_user_mfa_challenge(s, ctx, p.user_id, totp_code=totp_code)
        sess.step_up_verified_at = now
        return
    if password:
        user = s.get(AppUser, p.user_id)
        if user and user.password_hash and verify_password(user.password_hash, password):
            sess.step_up_verified_at = now
            return
        raise Unauthenticated("invalid step-up password")

    raise Forbidden(
        "step-up authentication required before revealing vault secrets",
        code="STEP_UP_REQUIRED",
    )
