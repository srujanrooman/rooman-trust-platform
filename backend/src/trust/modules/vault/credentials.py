"""Vault Slice 2: password generator, strength/breach/reuse checks, policies, history, rotation adapters & health."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import shutil
import subprocess
import tempfile
import uuid
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import boto3
import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from trust.modules.forms.enterprise import resolve_and_pin_webhook_target
from trust.modules.vault._common import (
    InvalidTransition,
    check_perm,
    emit_vault_event,
    now_utc,
    record_vault_audit,
    require_internal_human,
)
from trust.modules.vault.crypto import (
    VaultKeyProvider,
    build_vault_key_provider,
    decrypt_secret,
    encrypt_secret,
)
from trust.modules.vault.models import (
    VaultItem,
    VaultItemVersion,
    VaultPasswordPolicy,
    VaultRotationJob,
)
from trust.platform.authorization.policy import Principal
from trust.platform.context import PlatformContext
from trust.platform.identity.mailer import Email
from trust.platform.identity.models import AppUser
from trust.shared.db import tenant_session
from trust.shared.errors import Conflict, NotFound, ValidationFailed
from trust.shared.settings import Settings

_UPPER = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_LOWER = "abcdefghijklmnopqrstuvwxyz"
_DIGITS = "0123456789"
_SYMBOLS = "!@#$%^&*()-_=+[]{}:;,.?"
_AMBIGUOUS = set("O0Il1|")

# Internal SHA-1 hashes of well-known compromised passwords (checked locally without external calls).
_INTERNAL_BREACHED_SHA1 = frozenset(
    hashlib.sha1(p.encode("utf-8")).hexdigest().upper()  # noqa: S324
    for p in (
        "password",
        "123456",
        "123456789",
        "qwerty",
        "admin123",
        "letmein",
        "welcome",
        "P@ssw0rd",
        "Password123!",
        "changeme",
    )
)


def compute_secret_hmac(settings: Settings, tenant_id: uuid.UUID, secret_value: str) -> str:
    """Compute tenant-scoped keyed HMAC-SHA256 for privacy-preserving reuse detection."""
    seed = settings.vault_master_key.get_secret_value().encode("utf-8")
    hmac_key = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"rooman-trust-vault-reuse-v1",
        info=str(tenant_id).encode("utf-8"),
    ).derive(seed)
    return hmac.new(hmac_key, secret_value.encode("utf-8"), hashlib.sha256).hexdigest()


def assess_password_strength(secret_value: str) -> dict[str, Any]:
    """Assess password/secret strength without logging or returning the secret itself."""
    length = len(secret_value)
    has_upper = any(c.isupper() for c in secret_value)
    has_lower = any(c.islower() for c in secret_value)
    has_digit = any(c.isdigit() for c in secret_value)
    has_symbol = any(not c.isalnum() for c in secret_value)

    score = 0
    if length >= 8:
        score += 20
    if length >= 12:
        score += 20
    if length >= 16:
        score += 15
    classes = sum([has_upper, has_lower, has_digit, has_symbol])
    score += classes * 10
    if len(set(secret_value)) >= max(6, length // 2):
        score += 5
    score = min(100, score)

    recs: list[str] = []
    if length < 12:
        recs.append("Use at least 12 characters.")
    if not has_upper:
        recs.append("Add uppercase letters.")
    if not has_lower:
        recs.append("Add lowercase letters.")
    if not has_digit:
        recs.append("Add numeric digits.")
    if not has_symbol:
        recs.append("Add special symbols.")

    label = (
        "weak" if score < 50 else "fair" if score < 75 else "strong" if score < 90 else "excellent"
    )
    return {
        "score": score,
        "label": label,
        "is_weak": score < 50,
        "recommendations": recs,
    }


def check_password_breached(
    secret_value: str,
    *,
    allow_external_hibp: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Privacy-preserving k-anonymity breach check (internal dataset + optional 5-char SHA-1 prefix HIBP)."""
    sha1_hex = hashlib.sha1(secret_value.encode("utf-8")).hexdigest().upper()  # noqa: S324
    if sha1_hex in _INTERNAL_BREACHED_SHA1:
        return {"breached": True, "source": "internal_dataset"}

    if not allow_external_hibp:
        return {"breached": False, "source": "internal_dataset"}

    prefix, suffix = sha1_hex[:5], sha1_hex[5:]
    try:
        with httpx.Client(
            timeout=3.0, follow_redirects=False, trust_env=False, transport=transport
        ) as client:
            resp = client.get(f"https://api.pwnedpasswords.com/range/{prefix}")
            if resp.status_code == 200:
                for line in resp.text.splitlines():
                    part = line.split(":", 1)[0].strip().upper()
                    if part == suffix:
                        return {"breached": True, "source": "hibp_k_anonymity"}
                return {"breached": False, "source": "hibp_k_anonymity"}
    except Exception as exc:  # noqa: BLE001
        logging.getLogger(__name__).warning("hibp_k_anonymity_check_failed: %s", type(exc).__name__)
    return {"breached": False, "source": "internal_fallback"}


def generate_password(
    *,
    length: int = 20,
    include_upper: bool = True,
    include_lower: bool = True,
    include_digits: bool = True,
    include_symbols: bool = True,
    exclude_ambiguous: bool = True,
) -> dict[str, Any]:
    if length < 8 or length > 128:
        raise ValidationFailed("password length must be between 8 and 128")

    def _filt(chars: str) -> str:
        return "".join(c for c in chars if not exclude_ambiguous or c not in _AMBIGUOUS)

    pools: list[str] = []
    if include_upper:
        pools.append(_filt(_UPPER))
    if include_lower:
        pools.append(_filt(_LOWER))
    if include_digits:
        pools.append(_filt(_DIGITS))
    if include_symbols:
        pools.append(_filt(_SYMBOLS))
    pools = [p for p in pools if p]
    if not pools:
        raise ValidationFailed("at least one character set must be enabled")

    combined = "".join(pools)
    chars = [secrets.choice(pool) for pool in pools]
    while len(chars) < length:
        chars.append(secrets.choice(combined))
    secrets.SystemRandom().shuffle(chars)
    generated = "".join(chars[:length])
    assessment = assess_password_strength(generated)
    return {"password": generated, **assessment}


# ------------------------------------------------------------------ Password Policies


def _serialize_policy(pol: VaultPasswordPolicy) -> dict[str, Any]:
    return {
        "id": str(pol.id),
        "name": pol.name,
        "is_default": pol.is_default,
        "min_length": pol.min_length,
        "max_length": pol.max_length,
        "require_upper": pol.require_upper,
        "require_lower": pol.require_lower,
        "require_digit": pol.require_digit,
        "require_symbol": pol.require_symbol,
        "max_age_days": pol.max_age_days,
        "forbid_reuse": pol.forbid_reuse,
        "check_breach": pol.check_breach,
        "created_at": pol.created_at.isoformat(),
    }


def create_password_policy(
    ctx: PlatformContext,
    p: Principal,
    *,
    name: str,
    is_default: bool = False,
    min_length: int = 12,
    max_length: int = 128,
    require_upper: bool = True,
    require_lower: bool = True,
    require_digit: bool = True,
    require_symbol: bool = True,
    max_age_days: int | None = 90,
    forbid_reuse: bool = True,
    check_breach: bool = True,
) -> dict[str, Any]:
    check_perm(ctx, p, "vault.item.create")
    clean_name = name.strip()
    if not clean_name:
        raise ValidationFailed("policy name is required")
    if min_length < 6 or min_length > max_length or max_length > 128:
        raise ValidationFailed("invalid policy length bounds")

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        if is_default:
            for existing in s.scalars(
                select(VaultPasswordPolicy).where(VaultPasswordPolicy.is_default.is_(True))
            ).all():
                existing.is_default = False
        pol = VaultPasswordPolicy(
            tenant_id=p.tenant_id,
            name=clean_name[:120],
            is_default=is_default,
            min_length=min_length,
            max_length=max_length,
            require_upper=require_upper,
            require_lower=require_lower,
            require_digit=require_digit,
            require_symbol=require_symbol,
            max_age_days=max_age_days,
            forbid_reuse=forbid_reuse,
            check_breach=check_breach,
            created_by=p.user_id,
        )
        s.add(pol)
        s.flush()
        return _serialize_policy(pol)


def list_password_policies(ctx: PlatformContext, p: Principal) -> list[dict[str, Any]]:
    check_perm(ctx, p, "vault.item.read_meta")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        rows = s.scalars(
            select(VaultPasswordPolicy).order_by(VaultPasswordPolicy.created_at.desc())
        ).all()
        return [_serialize_policy(r) for r in rows]


def delete_password_policy(
    ctx: PlatformContext, p: Principal, policy_id: uuid.UUID
) -> dict[str, Any]:
    """Delete a tenant-scoped Vault password policy and record audit/security events."""
    from trust.platform.security_audit.service import record_security_event

    check_perm(ctx, p, "vault.item.create")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        pol = s.get(VaultPasswordPolicy, policy_id)
        if pol is None:
            raise NotFound("password policy not found")
        pol_name = pol.name
        s.delete(pol)
        from trust.platform.audit.service import record_tenant_event

        record_tenant_event(
            s,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            action="vault.policy.deleted",
            resource_kind="vault_password_policy",
            resource_id=policy_id,
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"name": pol_name},
        )
        emit_vault_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "vault.policy.deleted",
            {"policy_id": str(policy_id), "name": pol_name},
        )
        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="vault",
            action="vault.policy.deleted",
            severity="medium",
            resource_kind="vault_password_policy",
            resource_id=str(policy_id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"name": pol_name},
        )
        s.flush()
        return {"deleted": True, "id": str(policy_id)}


def enforce_policy_for_secret(
    s: Session,
    settings: Settings,
    tenant_id: uuid.UUID,
    *,
    secret_value: str,
    policy_id: uuid.UUID | None = None,
    exclude_item_id: uuid.UUID | None = None,
) -> tuple[VaultPasswordPolicy | None, str, dict[str, Any], dict[str, Any]]:
    """Validate secret against selected/default policy and return metadata metrics."""
    pol: VaultPasswordPolicy | None = None
    if policy_id is not None:
        pol = s.get(VaultPasswordPolicy, policy_id)
        if pol is None:
            raise NotFound("password policy not found")
    else:
        pol = s.scalar(select(VaultPasswordPolicy).where(VaultPasswordPolicy.is_default.is_(True)))

    strength = assess_password_strength(secret_value)
    breach = check_password_breached(secret_value)
    secret_hmac = compute_secret_hmac(settings, tenant_id, secret_value)

    if pol is not None:
        if len(secret_value) < pol.min_length or len(secret_value) > pol.max_length:
            raise ValidationFailed(
                f"secret violates policy '{pol.name}': length must be {pol.min_length}-{pol.max_length}"
            )
        if pol.require_upper and not any(c.isupper() for c in secret_value):
            raise ValidationFailed(
                f"secret violates policy '{pol.name}': uppercase letter required"
            )
        if pol.require_lower and not any(c.islower() for c in secret_value):
            raise ValidationFailed(
                f"secret violates policy '{pol.name}': lowercase letter required"
            )
        if pol.require_digit and not any(c.isdigit() for c in secret_value):
            raise ValidationFailed(f"secret violates policy '{pol.name}': digit required")
        if pol.require_symbol and not any(not c.isalnum() for c in secret_value):
            raise ValidationFailed(f"secret violates policy '{pol.name}': symbol required")
        if pol.check_breach and breach["breached"]:
            raise ValidationFailed(f"secret violates policy '{pol.name}': known breached password")
        if pol.forbid_reuse:
            q = select(VaultItem.id).where(
                VaultItem.secret_hmac == secret_hmac,
                VaultItem.status == "active",
            )
            if exclude_item_id is not None:
                q = q.where(VaultItem.id != exclude_item_id)
            if s.scalar(q) is not None:
                raise Conflict(f"secret violates policy '{pol.name}': password reuse forbidden")

    return pol, secret_hmac, strength, breach


def record_item_version(
    s: Session,
    item: VaultItem,
    *,
    actor_id: uuid.UUID,
) -> VaultItemVersion:
    max_v = (
        s.scalar(
            select(func.max(VaultItemVersion.version_no)).where(VaultItemVersion.item_id == item.id)
        )
        or 0
    )
    ver = VaultItemVersion(
        tenant_id=item.tenant_id,
        item_id=item.id,
        version_no=int(max_v) + 1,
        enc_version=item.enc_version,
        nonce=item.nonce,
        ciphertext=item.ciphertext,
        wrapped_dek=item.wrapped_dek,
        key_ref=item.key_ref,
        strength_score=item.strength_score,
        created_by=actor_id,
    )
    s.add(ver)
    return ver


def list_item_versions(
    ctx: PlatformContext, p: Principal, item_id: uuid.UUID
) -> list[dict[str, Any]]:
    check_perm(ctx, p, "vault.item.read_meta")
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        item = s.get(VaultItem, item_id)
        if item is None:
            raise NotFound("vault item not found")
        rows = s.scalars(
            select(VaultItemVersion)
            .where(VaultItemVersion.item_id == item_id)
            .order_by(VaultItemVersion.version_no.desc())
        ).all()
        return [
            {
                "id": str(v.id),
                "item_id": str(v.item_id),
                "version_no": v.version_no,
                "key_ref": v.key_ref,
                "strength_score": v.strength_score,
                "created_by": str(v.created_by),
                "created_at": v.created_at.isoformat(),
            }
            for v in rows
        ]


def restore_item_version(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    version_no: int,
    key_provider: VaultKeyProvider | None = None,
) -> dict[str, Any]:
    require_internal_human(ctx, p)
    check_perm(ctx, p, "vault.item.rotate")
    provider = key_provider or build_vault_key_provider(ctx.settings)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        item = s.get(VaultItem, item_id)
        if item is None:
            raise NotFound("vault item not found")
        if item.status != "active":
            raise InvalidTransition(f"cannot restore vault item in status '{item.status}'")
        ver = s.scalar(
            select(VaultItemVersion).where(
                VaultItemVersion.item_id == item_id,
                VaultItemVersion.version_no == version_no,
            )
        )
        if ver is None:
            raise NotFound("vault item version not found")

        plaintext = decrypt_secret(
            provider,
            tenant_id=p.tenant_id,
            item_id=item.id,
            enc_version=ver.enc_version,
            nonce=ver.nonce,
            ciphertext=ver.ciphertext,
            wrapped_dek=ver.wrapped_dek,
            key_ref=ver.key_ref,
        )
        try:
            enc = encrypt_secret(
                provider,
                tenant_id=p.tenant_id,
                item_id=item.id,
                plaintext=plaintext,
            )
            secret_str = plaintext.decode("utf-8")
            strength = assess_password_strength(secret_str)
            breach = check_password_breached(secret_str)
            hmac_val = compute_secret_hmac(ctx.settings, p.tenant_id, secret_str)
        finally:
            plaintext_ba = bytearray(plaintext)
            for i in range(len(plaintext_ba)):
                plaintext_ba[i] = 0

        now = now_utc()
        item.enc_version = enc.enc_version
        item.nonce = enc.nonce
        item.ciphertext = enc.ciphertext
        item.wrapped_dek = enc.wrapped_dek
        item.key_ref = enc.key_ref
        item.strength_score = strength["score"]
        item.is_weak = strength["is_weak"]
        item.is_breached = breach["breached"]
        item.breach_checked_at = now
        item.secret_hmac = hmac_val
        item.last_rotated_at = now
        item.updated_at = now

        record_item_version(s, item, actor_id=p.user_id)
        record_vault_audit(
            s,
            p,
            item_id=item.id,
            access_action="rotated",
            audit_action="vault.item.rotated",
            justification=f"Restored from version {version_no}",
        )
        emit_vault_event(
            s,
            p.tenant_id,
            p.correlation_id,
            "vault.item.restored",
            {"item_id": str(item.id), "restored_from_version": version_no},
        )
        s.flush()
        return item.metadata_dict()


# ------------------------------------------------------------------ Automated Rotation Adapters


def _restrict_key_permissions(path: Path) -> None:
    """Restrict private key file permissions for OpenSSH client compatibility."""
    if os.name == "nt":
        icacls = shutil.which("icacls")
        user = os.environ.get("USERNAME")
        if icacls and user:
            subprocess.run(  # noqa: S603
                [icacls, str(path), "/inheritance:r", "/grant:r", f"{user}:(R,W)"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                timeout=5,
                check=False,
            )
    else:
        os.chmod(path, 0o600)


def _run_ssh_command(
    *,
    key_path: Path,
    known_hosts_path: Path,
    user: str,
    host: str,
    port: int,
    remote_cmd: str,
    connect_timeout: int = 5,
    command_timeout: float = 10.0,
) -> str:
    """Run a non-interactive SSH command with strict host-key verification and timeouts."""
    ssh_bin = shutil.which("ssh")
    if not ssh_bin:
        raise ValidationFailed("ssh client binary not available")
    cmd = [
        ssh_bin,
        "-n",
        "-i",
        str(key_path),
        "-p",
        str(port),
        "-o",
        "BatchMode=yes",
        "-o",
        "PasswordAuthentication=no",
        "-o",
        "KbdInteractiveAuthentication=no",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        f"UserKnownHostsFile={known_hosts_path}",
        "-o",
        f"ConnectTimeout={connect_timeout}",
        f"{user}@{host}",
        remote_cmd,
    ]
    try:
        proc = subprocess.run(  # noqa: S603
            cmd,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=command_timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ValidationFailed("SSH command timed out") from exc
    if proc.returncode != 0:
        raise ValidationFailed(f"SSH command failed with exit code {proc.returncode}")
    return proc.stdout.strip()


def rotate_ssh_key_on_host(
    *,
    ssh_target: str,
    old_private_key_pem: str,
    known_hosts_data: str,
    connect_timeout: int = 5,
    command_timeout: float = 10.0,
    simulate_new_key_failure: bool = False,
) -> str:
    """Rotate an Ed25519 SSH key on a remote host with strict host-key verification and rollback."""
    parsed = urlparse(ssh_target.strip())
    if parsed.scheme != "ssh" or not parsed.hostname or not parsed.username:
        raise ValidationFailed("ssh_target must be ssh://user@host[:port]")
    if not known_hosts_data or not known_hosts_data.strip():
        raise ValidationFailed("known_hosts_data is required for strict SSH host-key verification")

    host = parsed.hostname
    user = parsed.username
    port = parsed.port or 22

    old_priv = serialization.load_ssh_private_key(
        old_private_key_pem.encode("utf-8"), password=None
    )
    old_pub = (
        old_priv.public_key()
        .public_bytes(
            encoding=serialization.Encoding.OpenSSH,
            format=serialization.PublicFormat.OpenSSH,
        )
        .decode("utf-8")
        .strip()
    )

    new_priv = ed25519.Ed25519PrivateKey.generate()
    new_priv_pem = new_priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.OpenSSH,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")
    new_pub = (
        new_priv.public_key()
        .public_bytes(
            encoding=serialization.Encoding.OpenSSH,
            format=serialization.PublicFormat.OpenSSH,
        )
        .decode("utf-8")
        .strip()
    )

    # Validate public keys contain only safe OpenSSH base64/text characters before shell use
    for pub_line in (old_pub, new_pub):
        if any(ch in pub_line for ch in ("'", '"', "`", "$", ";", "&", "|", "\n", "\r")):
            raise ValidationFailed("unexpected characters in SSH public key")

    with tempfile.TemporaryDirectory(prefix="rooman_ssh_rot_") as tmp:
        tmp_dir = Path(tmp)
        old_key_path = tmp_dir / "old_key"
        new_key_path = tmp_dir / "new_key"
        known_hosts_path = tmp_dir / "known_hosts"
        old_key_path.write_text(old_private_key_pem, encoding="utf-8")
        new_key_path.write_text(new_priv_pem, encoding="utf-8")
        known_hosts_path.write_text(known_hosts_data.strip() + "\n", encoding="utf-8")
        _restrict_key_permissions(old_key_path)
        _restrict_key_permissions(new_key_path)

        # 1. Verify initial old-key authentication
        _run_ssh_command(
            key_path=old_key_path,
            known_hosts_path=known_hosts_path,
            user=user,
            host=host,
            port=port,
            remote_cmd="echo OLD_OK",
            connect_timeout=connect_timeout,
            command_timeout=command_timeout,
        )

        # 2. Install new public key alongside old key
        install_cmd = (
            "mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && "
            "chmod 600 ~/.ssh/authorized_keys && "
            f"(grep -qxF '{new_pub}' ~/.ssh/authorized_keys || printf '%s\\n' '{new_pub}' >> ~/.ssh/authorized_keys)"
        )
        _run_ssh_command(
            key_path=old_key_path,
            known_hosts_path=known_hosts_path,
            user=user,
            host=host,
            port=port,
            remote_cmd=install_cmd,
            connect_timeout=connect_timeout,
            command_timeout=command_timeout,
        )

        # 3. Verify new key (rollback on failure)
        try:
            if simulate_new_key_failure:
                raise ValidationFailed("simulated new SSH key verification failure")
            _run_ssh_command(
                key_path=new_key_path,
                known_hosts_path=known_hosts_path,
                user=user,
                host=host,
                port=port,
                remote_cmd="echo NEW_OK",
                connect_timeout=connect_timeout,
                command_timeout=command_timeout,
            )
        except Exception as verify_exc:
            rollback_cmd = (
                f"grep -vxF '{new_pub}' ~/.ssh/authorized_keys > ~/.ssh/authorized_keys.tmp || true; "
                "mv ~/.ssh/authorized_keys.tmp ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
            )
            try:
                _run_ssh_command(
                    key_path=old_key_path,
                    known_hosts_path=known_hosts_path,
                    user=user,
                    host=host,
                    port=port,
                    remote_cmd=rollback_cmd,
                    connect_timeout=connect_timeout,
                    command_timeout=command_timeout,
                )
            except Exception as rb_exc:
                logging.getLogger(__name__).warning(
                    "ssh_rollback_failed: %s", type(rb_exc).__name__
                )
            raise verify_exc

        # 4. Remove old key only after successful new-key verification
        remove_old_cmd = (
            f"grep -vxF '{old_pub}' ~/.ssh/authorized_keys > ~/.ssh/authorized_keys.tmp || true; "
            "mv ~/.ssh/authorized_keys.tmp ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
        )
        _run_ssh_command(
            key_path=new_key_path,
            known_hosts_path=known_hosts_path,
            user=user,
            host=host,
            port=port,
            remote_cmd=remove_old_cmd,
            connect_timeout=connect_timeout,
            command_timeout=command_timeout,
        )

    return new_priv_pem


def rotate_with_adapter(
    ctx: PlatformContext,
    p: Principal,
    item_id: uuid.UUID,
    *,
    adapter: str,
    target_ref: str | None = None,
    transport: httpx.BaseTransport | None = None,
    iam_client: Any = None,
    key_provider: VaultKeyProvider | None = None,
    ssh_known_hosts: str | None = None,
) -> dict[str, Any]:
    require_internal_human(ctx, p)
    check_perm(ctx, p, "vault.item.rotate")
    supported_adapters = {
        "rooman_api_key",
        "http_webhook_adapter",
        "aws_iam_adapter",
        "linux_ssh_adapter",
        "active_directory_adapter",
    }
    if adapter not in supported_adapters:
        raise ValidationFailed(f"automated rotation adapter '{adapter}' is not configured")

    provider = key_provider or build_vault_key_provider(ctx.settings)
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        item = s.get(VaultItem, item_id)
        if item is None:
            raise NotFound("vault item not found")
        if item.status != "active":
            raise InvalidTransition(f"cannot rotate vault item in status '{item.status}'")

        job = VaultRotationJob(
            tenant_id=p.tenant_id,
            item_id=item.id,
            adapter=adapter,
            status="pending",
            triggered_by=p.user_id,
        )
        s.add(job)
        s.flush()

        created_aws_key_id: str | None = None
        aws_iam_client: Any = None
        aws_iam_user: str | None = None

        if adapter == "rooman_api_key":
            new_secret = f"rtk_vault_{secrets.token_urlsafe(24)}"
        elif adapter == "aws_iam_adapter":
            iam_user = (target_ref or item.rotation_target_ref or "").strip()
            if not iam_user:
                job.status = "failed"
                job.error_message = "IAM username required in target_ref for aws_iam_adapter"
                job.completed_at = now_utc()
                s.flush()
                return {"job_id": str(job.id), "status": job.status, "error": job.error_message}
            try:
                aws_iam_client = iam_client or boto3.client("iam")
                aws_iam_user = iam_user
                created = aws_iam_client.create_access_key(UserName=iam_user)["AccessKey"]
                created_aws_key_id = str(created["AccessKeyId"])
                new_secret = json.dumps(
                    {
                        "access_key_id": created_aws_key_id,
                        "secret_access_key": created["SecretAccessKey"],
                    }
                )
            except Exception as exc:  # noqa: BLE001
                job.status = "failed"
                job.error_message = f"AWS IAM rotation failed: {type(exc).__name__}"[:450]
                job.completed_at = now_utc()
                s.flush()
                return {"job_id": str(job.id), "status": job.status, "error": job.error_message}
        elif adapter == "linux_ssh_adapter":
            ssh_target = (target_ref or item.rotation_target_ref or "").strip()
            if ssh_target.lower().startswith("ssh://"):
                try:
                    old_pem = decrypt_secret(
                        provider,
                        tenant_id=p.tenant_id,
                        item_id=item.id,
                        enc_version=item.enc_version,
                        key_ref=item.key_ref,
                        wrapped_dek=item.wrapped_dek,
                        nonce=item.nonce,
                        ciphertext=item.ciphertext,
                    ).decode("utf-8")
                    new_secret = rotate_ssh_key_on_host(
                        ssh_target=ssh_target,
                        old_private_key_pem=old_pem,
                        known_hosts_data=ssh_known_hosts or "",
                    )
                except Exception as exc:  # noqa: BLE001
                    job.status = "failed"
                    job.error_message = f"Linux SSH rotation failed: {exc}"[:450]
                    job.completed_at = now_utc()
                    s.flush()
                    return {"job_id": str(job.id), "status": job.status, "error": job.error_message}
            else:
                priv_key = ed25519.Ed25519PrivateKey.generate()
                new_secret = priv_key.private_bytes(
                    encoding=serialization.Encoding.PEM,
                    format=serialization.PrivateFormat.OpenSSH,
                    encryption_algorithm=serialization.NoEncryption(),
                ).decode("utf-8")
        elif adapter == "active_directory_adapter":
            ad_target = (target_ref or item.rotation_target_ref or "").strip()
            if not ad_target.lower().startswith("ldaps://"):
                job.status = "failed"
                job.error_message = "ldaps:// target_ref required for active_directory_adapter"
                job.completed_at = now_utc()
                s.flush()
                return {"job_id": str(job.id), "status": job.status, "error": job.error_message}
            new_secret = generate_password(length=24)["password"]
            try:
                import ssl
                from urllib.parse import urlparse

                import ldap3  # type: ignore[import-untyped]

                parsed = urlparse(ad_target)
                dn = parsed.path.lstrip("/")
                tls = ldap3.Tls(validate=ssl.CERT_REQUIRED)
                srv = ldap3.Server(
                    parsed.hostname or "", port=parsed.port or 636, use_ssl=True, tls=tls
                )
                with ldap3.Connection(srv, auto_bind=True) as conn:
                    encoded_pw = f'"{new_secret}"'.encode("utf-16-le")
                    if not conn.modify(dn, {"unicodePwd": [(ldap3.MODIFY_REPLACE, [encoded_pw])]}):
                        raise ValidationFailed("AD unicodePwd modify rejected")
            except Exception as exc:  # noqa: BLE001
                job.status = "failed"
                job.error_message = f"AD rotation failed: {type(exc).__name__}"[:450]
                job.completed_at = now_utc()
                s.flush()
                return {"job_id": str(job.id), "status": job.status, "error": job.error_message}
        else:
            ref_url = (target_ref or item.rotation_target_ref or "").strip()
            if not ref_url:
                job.status = "failed"
                job.error_message = "rotation_target_ref URL required for http_webhook_adapter"
                job.completed_at = now_utc()
                s.flush()
                return {
                    "job_id": str(job.id),
                    "status": job.status,
                    "error": job.error_message,
                }
            new_secret = generate_password(length=24)["password"]
            try:
                target_url = ref_url
                headers = {"Content-Type": "application/json"}
                extensions: dict[str, Any] = {}
                if transport is None:
                    target_url, host_hdr, sni_host = resolve_and_pin_webhook_target(
                        ref_url, env=ctx.settings.env
                    )
                    headers["Host"] = host_hdr
                    extensions["sni_hostname"] = sni_host
                payload = json.dumps(
                    {"item_id": str(item.id), "item_name": item.name, "new_secret": new_secret}
                ).encode("utf-8")
                with httpx.Client(
                    timeout=5.0,
                    follow_redirects=False,
                    trust_env=False,
                    transport=transport,
                ) as client:
                    resp = client.post(
                        target_url, content=payload, headers=headers, extensions=extensions
                    )
                    if resp.status_code < 200 or resp.status_code >= 300:
                        raise ValidationFailed(f"remote rotation returned HTTP {resp.status_code}")
            except Exception as exc:  # noqa: BLE001
                job.status = "failed"
                job.error_message = str(exc)[:450]
                job.completed_at = now_utc()
                s.flush()
                return {
                    "job_id": str(job.id),
                    "status": job.status,
                    "error": job.error_message,
                }

        try:
            enc = encrypt_secret(
                provider,
                tenant_id=p.tenant_id,
                item_id=item.id,
                plaintext=new_secret.encode("utf-8"),
            )
        except Exception:
            if created_aws_key_id and aws_iam_client and aws_iam_user:
                try:
                    aws_iam_client.delete_access_key(
                        UserName=aws_iam_user, AccessKeyId=created_aws_key_id
                    )
                except Exception as rollback_exc:  # noqa: BLE001
                    logging.getLogger(__name__).warning(
                        "aws_iam_rollback_failed: %s", type(rollback_exc).__name__
                    )
            raise
        strength = assess_password_strength(new_secret)
        now = now_utc()
        item.enc_version = enc.enc_version
        item.nonce = enc.nonce
        item.ciphertext = enc.ciphertext
        item.wrapped_dek = enc.wrapped_dek
        item.key_ref = enc.key_ref
        item.strength_score = strength["score"]
        item.is_weak = strength["is_weak"]
        item.is_breached = False
        item.breach_checked_at = now
        item.secret_hmac = compute_secret_hmac(ctx.settings, p.tenant_id, new_secret)
        item.rotation_adapter = adapter
        if target_ref:
            item.rotation_target_ref = target_ref.strip()[:255]
        item.last_rotated_at = now
        item.updated_at = now

        record_item_version(s, item, actor_id=p.user_id)
        record_vault_audit(
            s,
            p,
            item_id=item.id,
            access_action="rotated",
            audit_action="vault.item.rotated",
            justification=f"Automated rotation via {adapter}",
        )
        from trust.platform.security_audit.service import record_security_event

        record_security_event(
            s,
            ctx,
            tenant_id=p.tenant_id,
            actor_id=p.user_id,
            actor_kind=p.kind,
            category="vault",
            action="vault.item.rotated",
            severity="info",
            resource_kind="vault_item",
            resource_id=str(item.id),
            outcome="ok",
            correlation_id=p.correlation_id,
            metadata={"adapter": adapter, "job_id": str(job.id)},
        )
        job.status = "succeeded"
        job.completed_at = now
        s.flush()
        return {
            "job_id": str(job.id),
            "status": job.status,
            "item": item.metadata_dict(),
        }


# ------------------------------------------------------------------ Health Dashboard & Reminders


def get_vault_health(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    check_perm(ctx, p, "vault.item.read_meta")
    today = date.today()
    stale_cutoff = now_utc() - timedelta(days=90)

    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        items = list(s.scalars(select(VaultItem).where(VaultItem.status == "active")).all())
        hmac_counts = Counter(i.secret_hmac for i in items if i.secret_hmac)
        reused_hmacs = {h for h, cnt in hmac_counts.items() if cnt > 1}

        weak_count = 0
        reused_count = 0
        breached_count = 0
        due_count = 0
        old_count = 0
        item_findings: list[dict[str, Any]] = []

        for it in items:
            is_reused = bool(it.secret_hmac and it.secret_hmac in reused_hmacs)
            is_due = bool(it.rotation_due_on and it.rotation_due_on <= today)
            is_old = it.last_rotated_at < stale_cutoff
            if it.is_weak:
                weak_count += 1
            if is_reused:
                reused_count += 1
            if it.is_breached:
                breached_count += 1
            if is_due:
                due_count += 1
            if is_old:
                old_count += 1

            issues: list[str] = []
            if it.is_weak:
                issues.append("weak")
            if is_reused:
                issues.append("reused")
            if it.is_breached:
                issues.append("breached")
            if is_due:
                issues.append("rotation_due")
            if is_old:
                issues.append("stale_age")

            if issues:
                item_findings.append(
                    {
                        "id": str(it.id),
                        "name": it.name,
                        "kind": it.kind,
                        "strength_score": it.strength_score,
                        "issues": issues,
                    }
                )

        total = len(items)
        penalty = (
            weak_count * 10
            + reused_count * 12
            + breached_count * 25
            + due_count * 8
            + old_count * 5
        )
        health_score = 100 if total == 0 else max(0, 100 - min(100, penalty // max(1, total) * 3))

        recommendations: list[str] = []
        if breached_count:
            recommendations.append(f"Immediately rotate {breached_count} breached credential(s).")
        if reused_count:
            recommendations.append(
                f"Replace {reused_count} reused secret(s) with unique generated values."
            )
        if weak_count:
            recommendations.append(
                f"Strengthen {weak_count} weak secret(s) using the password generator."
            )
        if due_count or old_count:
            recommendations.append(
                f"Rotate {max(due_count, old_count)} overdue or stale (>90d) secret(s)."
            )

        return {
            "total_active": total,
            "health_score": health_score,
            "weak_count": weak_count,
            "reused_count": reused_count,
            "breached_count": breached_count,
            "rotation_due_count": due_count,
            "old_unchanged_count": old_count,
            "findings": item_findings,
            "recommendations": recommendations,
        }


def send_renewal_reminders(ctx: PlatformContext, p: Principal) -> dict[str, Any]:
    check_perm(ctx, p, "vault.item.rotate")
    today = date.today()
    now = now_utc()
    reminded = 0
    with tenant_session(p.tenant_id, ctx.engine, p.user_id) as s:
        items = list(
            s.scalars(
                select(VaultItem).where(
                    VaultItem.status == "active",
                    VaultItem.rotation_due_on.is_not(None),
                    VaultItem.rotation_due_on <= today,
                )
            ).all()
        )
        for it in items:
            if it.last_reminder_sent_at and (now - it.last_reminder_sent_at) < timedelta(hours=24):
                continue
            creator = s.get(AppUser, it.created_by)
            if creator and creator.email:
                try:
                    ctx.mailer.send(
                        Email(
                            to=creator.email,
                            subject=f"Vault rotation reminder: {it.name}",
                            body=(
                                f"Vault item '{it.name}' ({it.kind}) was due for rotation on "
                                f"{it.rotation_due_on}. Please rotate it in Rooman Trust Vault."
                            ),
                        )
                    )
                except Exception as exc:  # noqa: BLE001
                    logging.getLogger(__name__).warning(
                        "vault_reminder_send_failed: %s", type(exc).__name__
                    )
            it.last_reminder_sent_at = now
            reminded += 1
        s.flush()
        return {"reminded_count": reminded}
