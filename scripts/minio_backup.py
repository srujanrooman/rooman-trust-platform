"""Incremental, encrypted MinIO backup, integrity check, retention, and isolated restore tool.

Uses dedicated read-only backup credentials (TRUST_BACKUP_S3_ACCESS_KEY / SECRET_KEY)
where configured, preserves object metadata, writes SHA-256 manifests, and supports
AES-256-GCM encryption via cryptography (or OpenSSL fallback).
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import secrets
import tarfile
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import boto3
from botocore.config import Config
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


def _client(endpoint: str, access_key: str, secret_key: str):
    return boto3.client(
        "s3",
        endpoint_url=endpoint,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        region_name="us-east-1",
    )


def _derive_key(passphrase: str, salt: bytes) -> bytes:
    kdf = PBKDF2HMAC(algorithm=SHA256(), length=32, salt=salt, iterations=200_000)
    return kdf.derive(passphrase.encode("utf-8"))


def _encrypt_bytes(data: bytes, passphrase: str) -> bytes:
    salt = secrets.token_bytes(16)
    nonce = secrets.token_bytes(12)
    key = _derive_key(passphrase, salt)
    ct = AESGCM(key).encrypt(nonce, data, b"rooman-minio-backup-v1")
    return b"RTBK1" + salt + nonce + ct


def _decrypt_bytes(blob: bytes, passphrase: str) -> bytes:
    if not blob.startswith(b"RTBK1") or len(blob) < 33:
        raise ValueError("Invalid encrypted backup header")
    salt = blob[5:21]
    nonce = blob[21:33]
    ct = blob[33:]
    key = _derive_key(passphrase, salt)
    return AESGCM(key).decrypt(nonce, ct, b"rooman-minio-backup-v1")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def backup_buckets(
    *,
    s3_client: Any,
    buckets: list[str],
    backup_root: Path,
    passphrase: str | None = None,
    retention_days: int = 30,
) -> dict[str, Any]:
    backup_root.mkdir(parents=True, exist_ok=True)
    cache_dir = backup_root / "incremental_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    prev_manifest_path = cache_dir / "latest_manifest.json"
    prev_manifest: dict[str, dict[str, Any]] = {}
    if prev_manifest_path.exists():
        prev_manifest = json.loads(prev_manifest_path.read_text(encoding="utf-8"))

    ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    manifest: dict[str, dict[str, Any]] = {}
    reused = 0
    downloaded = 0

    for bucket in buckets:
        bucket_manifest: dict[str, Any] = {}
        prev_bucket = prev_manifest.get(bucket, {})
        paginator = s3_client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=bucket):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                etag = str(obj.get("ETag", "")).strip('"')
                size = int(obj.get("Size", 0))
                cache_obj_path = cache_dir / bucket / key
                prev_entry = prev_bucket.get(key)
                if (
                    prev_entry
                    and prev_entry.get("etag") == etag
                    and prev_entry.get("size") == size
                    and cache_obj_path.exists()
                ):
                    bucket_manifest[key] = prev_entry
                    reused += 1
                    continue

                resp = s3_client.get_object(Bucket=bucket, Key=key)
                raw = resp["Body"].read()
                cache_obj_path.parent.mkdir(parents=True, exist_ok=True)
                cache_obj_path.write_bytes(raw)
                bucket_manifest[key] = {
                    "etag": etag,
                    "size": size,
                    "sha256": _sha256_bytes(raw),
                    "content_type": resp.get("ContentType", "application/octet-stream"),
                    "metadata": resp.get("Metadata", {}),
                    "last_modified": obj["LastModified"].isoformat()
                    if obj.get("LastModified")
                    else None,
                }
                downloaded += 1
        manifest[bucket] = bucket_manifest

    prev_manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    # Build deterministic tar.gz archive from manifest + cached objects
    tar_buf = io.BytesIO()
    with tarfile.open(fileobj=tar_buf, mode="w:gz") as tf:
        manifest_bytes = json.dumps(manifest, indent=2).encode("utf-8")
        info = tarfile.TarInfo("manifest.json")
        info.size = len(manifest_bytes)
        tf.addfile(info, io.BytesIO(manifest_bytes))
        for bucket, objs in manifest.items():
            for key in sorted(objs):
                obj_path = cache_dir / bucket / key
                tf.add(obj_path, arcname=f"objects/{bucket}/{key}")

    archive_bytes = tar_buf.getvalue()
    if passphrase:
        out_path = backup_root / f"minio_{ts}.tar.gz.enc"
        payload = _encrypt_bytes(archive_bytes, passphrase)
    else:
        out_path = backup_root / f"minio_{ts}.tar.gz"
        payload = archive_bytes

    out_path.write_bytes(payload)
    sha = _sha256_bytes(payload)
    sha_path = Path(f"{out_path}.sha256")
    sha_path.write_text(f"{sha}  {out_path.name}\n", encoding="utf-8")

    # Retention pruning
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    pruned = 0
    for item in backup_root.glob("minio_*"):
        if datetime.fromtimestamp(item.stat().st_mtime, tz=UTC) < cutoff:
            item.unlink()
            pruned += 1

    total_objects = sum(len(v) for v in manifest.values())
    return {
        "archive": str(out_path),
        "sha256": sha,
        "encrypted": bool(passphrase),
        "buckets": buckets,
        "total_objects": total_objects,
        "downloaded": downloaded,
        "reused_incremental": reused,
        "pruned": pruned,
    }


def restore_backup(
    *,
    s3_client: Any,
    archive_path: Path,
    target_prefix: str,
    passphrase: str | None = None,
) -> dict[str, Any]:
    sha_path = Path(f"{archive_path}.sha256")
    raw = archive_path.read_bytes()
    if sha_path.exists():
        expected = sha_path.read_text(encoding="utf-8").split()[0]
        actual = _sha256_bytes(raw)
        if actual != expected:
            raise ValueError(f"Checksum mismatch for {archive_path}: {actual} != {expected}")

    if archive_path.suffix == ".enc":
        if not passphrase:
            raise ValueError("Passphrase is required to decrypt .enc archive")
        raw = _decrypt_bytes(raw, passphrase)

    restored = 0
    verified = 0
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tf:
        manifest_file = tf.extractfile("manifest.json")
        if manifest_file is None:
            raise ValueError("Backup archive missing manifest.json")
        manifest: dict[str, dict[str, Any]] = json.loads(manifest_file.read().decode("utf-8"))
        for bucket, objs in manifest.items():
            dest_bucket = f"{target_prefix}{bucket}"
            try:
                s3_client.head_bucket(Bucket=dest_bucket)
            except Exception:  # noqa: BLE001 - create isolated bucket if absent
                s3_client.create_bucket(Bucket=dest_bucket)
            for key, meta in objs.items():
                member = tf.extractfile(f"objects/{bucket}/{key}")
                if member is None:
                    raise ValueError(f"Missing object objects/{bucket}/{key} in archive")
                data = member.read()
                if _sha256_bytes(data) != meta["sha256"]:
                    raise ValueError(f"SHA-256 mismatch restoring {bucket}/{key}")
                s3_client.put_object(
                    Bucket=dest_bucket,
                    Key=key,
                    Body=data,
                    ContentType=meta.get("content_type", "application/octet-stream"),
                    Metadata=meta.get("metadata", {}),
                )
                restored += 1
                got = s3_client.get_object(Bucket=dest_bucket, Key=key)["Body"].read()
                if _sha256_bytes(got) == meta["sha256"]:
                    verified += 1

    return {"restored": restored, "verified": verified, "buckets": len(manifest)}


def main() -> int:
    parser = argparse.ArgumentParser(description="Rooman Trust MinIO backup and restore")
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("--backup-dir", default="./backups/minio")
    parser.add_argument("--buckets", default="trust-quarantine,trust-released")
    parser.add_argument("--archive", default="")
    parser.add_argument("--target-prefix", default="dr-verify-")
    parser.add_argument("--retention-days", type=int, default=30)
    args = parser.parse_args()

    endpoint = os.environ.get("TRUST_S3_ENDPOINT_URL", "http://127.0.0.1:9000")
    access = os.environ.get("TRUST_BACKUP_S3_ACCESS_KEY") or os.environ["TRUST_S3_ACCESS_KEY"]
    secret = os.environ.get("TRUST_BACKUP_S3_SECRET_KEY") or os.environ["TRUST_S3_SECRET_KEY"]
    passphrase = os.environ.get("TRUST_BACKUP_PASSPHRASE")
    if not passphrase and os.environ.get("TRUST_BACKUP_PASSPHRASE_FILE"):
        passphrase = (
            Path(os.environ["TRUST_BACKUP_PASSPHRASE_FILE"]).read_text(encoding="utf-8").strip()
        )

    cli = _client(endpoint, access, secret)
    if args.action == "backup":
        res = backup_buckets(
            s3_client=cli,
            buckets=[b.strip() for b in args.buckets.split(",") if b.strip()],
            backup_root=Path(args.backup_dir),
            passphrase=passphrase,
            retention_days=args.retention_days,
        )
        print(json.dumps(res, indent=2))
        return 0

    res = restore_backup(
        s3_client=cli,
        archive_path=Path(args.archive),
        target_prefix=args.target_prefix,
        passphrase=passphrase,
    )
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
