#!/usr/bin/env bash
# Encrypted PostgreSQL + MinIO backup script with SHA-256 manifest and retention pruning.
# Usage:
#   BACKUP_ENCRYPTION_PASSPHRASE=... PGHOST=127.0.0.1 PGPORT=5432 PGUSER=trust_owner \
#   PGPASSWORD=... PGDATABASE=trust BACKUP_DIR=./backups ./scripts/backup_and_verify.sh
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups}"
BACKUP_RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
TARGET_DIR="${BACKUP_DIR}/${STAMP}"

PGHOST="${PGHOST:-127.0.0.1}"
PGPORT="${PGPORT:-5432}"
PGUSER="${PGUSER:-trust_owner}"
PGDATABASE="${PGDATABASE:-rooman_trust}"

if [ -z "${BACKUP_ENCRYPTION_PASSPHRASE:-}" ]; then
  echo "ERROR: BACKUP_ENCRYPTION_PASSPHRASE is required for encrypted backups." >&2
  exit 2
fi

mkdir -p "$TARGET_DIR"

DUMP_RAW="${TARGET_DIR}/db.dump"
DUMP_ENC="${TARGET_DIR}/db.dump.enc"
ROLES_RAW="${TARGET_DIR}/roles.sql"
ROLES_ENC="${TARGET_DIR}/roles.sql.enc"

# 1. PostgreSQL dump + cluster roles
if [ -n "${PG_CONTAINER:-}" ]; then
  docker exec -e PGPASSWORD="${PGPASSWORD:-}" "$PG_CONTAINER" \
    pg_dump -U "$PGUSER" -Fc "$PGDATABASE" > "$DUMP_RAW"
  docker exec -e PGPASSWORD="${PGPASSWORD:-}" "$PG_CONTAINER" \
    pg_dumpall -U "$PGUSER" --roles-only > "$ROLES_RAW"
else
  pg_dump -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -Fc "$PGDATABASE" > "$DUMP_RAW"
  pg_dumpall -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" --roles-only > "$ROLES_RAW"
fi

# 2. Encrypt with AES-256-CBC + PBKDF2 and remove plaintext intermediates
openssl enc -aes-256-cbc -pbkdf2 -salt -in "$DUMP_RAW" -out "$DUMP_ENC" -pass env:BACKUP_ENCRYPTION_PASSPHRASE
openssl enc -aes-256-cbc -pbkdf2 -salt -in "$ROLES_RAW" -out "$ROLES_ENC" -pass env:BACKUP_ENCRYPTION_PASSPHRASE
rm -f "$DUMP_RAW" "$ROLES_RAW"

# 3. Optional MinIO mirror when MC_ALIAS is configured
if [ -n "${MC_ALIAS:-}" ] && command -v mc >/dev/null 2>&1; then
  mkdir -p "${TARGET_DIR}/minio"
  mc mirror --quiet "${MC_ALIAS}/trust-quarantine" "${TARGET_DIR}/minio/trust-quarantine" || true
  mc mirror --quiet "${MC_ALIAS}/trust-released" "${TARGET_DIR}/minio/trust-released"
fi

# 4. Compute SHA-256 checksums
(
  cd "$TARGET_DIR"
  shasum -a 256 db.dump.enc roles.sql.enc > SHA256SUMS 2>/dev/null || sha256sum db.dump.enc roles.sql.enc > SHA256SUMS
)

# 5. Prune expired backups
find "$BACKUP_DIR" -mindepth 1 -maxdepth 1 -type d -mtime +"$BACKUP_RETENTION_DAYS" -exec rm -rf {} + 2>/dev/null || true

printf '{"timestamp":"%s","database":"%s","encrypted":true,"path":"%s"}\n' "$STAMP" "$PGDATABASE" "$TARGET_DIR"
