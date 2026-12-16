# Rooman Trust — Backup & Disaster Recovery Plan

---

## 1. Recovery Objectives & Status

- **PostgreSQL Encrypted Backup & Isolated Restore:** **Completed and tested** (`scripts/backup_postgres.sh`, isolated `trust_dr_verify` restore verified 111 tables, 97 RLS tables, 156 tenants).
- **MinIO Encrypted Incremental Backup & Isolated Restore:** **Completed and tested** (`scripts/minio_backup.py` + `infrastructure/storage/minio-backup-policy.json`, 231/231 objects SHA-256 verified in isolated `dr-verify-*` buckets).
- **Off-Host Storage Replication:** **Requires a second server or external backup destination** (mount off-host NAS/S3 target before production cutover).

---

## 2. PostgreSQL Automated Backup & Restore

- Script: [`scripts/backup_postgres.sh`](../scripts/backup_postgres.sh) (`pg_dump -Fc`, `pg_restore --list` integrity check, AES-256-CBC PBKDF2 encryption, `.sha256` manifest, 30-day retention).
- **Isolated Verification Evidence:** `pg_dump` (`881K`, SHA-256 `9f16d8cff44aed0a6c8ee5b5c92eff739ea1126ef2bbf11d8972ee9e5d720e05`) restored cleanly to `trust_dr_verify` (111 tables, 97 RLS tables, 156 tenants) and dropped cleanly.

---

## 3. MinIO Object Storage Backup & Restore

- Script: [`scripts/minio_backup.py`](../scripts/minio_backup.py)
- Minimum-privilege IAM policy: [`infrastructure/storage/minio-backup-policy.json`](../infrastructure/storage/minio-backup-policy.json) (`s3:GetBucketLocation`, `s3:ListBucket`, `s3:GetObject`, `s3:GetObjectTagging` only).
- **Features:** Incremental `ETag` + `Size` cache, preserves `ContentType` and custom `Metadata`, writes SHA-256 checksums per object and per archive, encrypts with AES-256-GCM (`PBKDF2HMAC` 200k iterations), and prunes snapshots older than `BACKUP_RETENTION_DAYS` (default `30`).
- **Isolated Verification Evidence (Executed against live local MinIO):**
  1. Initial backup: `231` objects across `trust-quarantine` and `trust-released` (`downloaded: 231`, `encrypted: True`, `sha256: ab345f0a...`).
  2. Incremental backup: `231` objects (`downloaded: 0`, `reused_incremental: 231`, `sha256: b53efbbe...`).
  3. Isolated restore into `dr-verify-*` buckets: `{'restored': 231, 'verified': 231, 'buckets': 2}` (every object SHA-256 verified after upload, then `dr-verify-*` buckets deleted cleanly).

### Restore Command (MinIO)
```bash
TRUST_S3_ENDPOINT_URL=http://minio:9000 \
TRUST_S3_ACCESS_KEY=... TRUST_S3_SECRET_KEY=... \
TRUST_BACKUP_PASSPHRASE_FILE=/etc/rooman-trust/backup.pass \
python scripts/minio_backup.py restore --archive /var/backups/rooman-trust/minio/minio_YYYYMMDDTHHMMSSZ.tar.gz.enc --target-prefix ""
```

---

## 4. Migration Rollback

Run `scripts/backup_postgres.sh` before every `alembic upgrade head`. All migrations (`0001`–`0021`) include `downgrade()`; for destructive schema rollbacks where data must be retained, restore from the pre-migration encrypted dump.
