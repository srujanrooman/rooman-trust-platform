#!/usr/bin/env bash
# Automated encrypted PostgreSQL backup, integrity check, and retention pruning for Rooman Trust.
# Usage:
#   TRUST_BACKUP_PASSPHRASE_FILE=/etc/rooman-trust/backup.pass ./scripts/backup_postgres.sh
set -euo pipefail

BACKUP_DIR="${BACKUP_DIR:-./backups/postgres}"
RETENTION_DAYS="${BACKUP_RETENTION_DAYS:-30}"
POSTGRES_CONTAINER="${POSTGRES_CONTAINER:-rooman-trust-platform-postgres-1}"
POSTGRES_USER="${POSTGRES_USER:-trust_owner}"
POSTGRES_DB="${POSTGRES_DB:-trust}"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RAW_DUMP="${BACKUP_DIR}/trust_${TIMESTAMP}.dump"
ENC_DUMP="${RAW_DUMP}.enc"
SHA_FILE="${ENC_DUMP}.sha256"

mkdir -p "${BACKUP_DIR}"
chmod 700 "${BACKUP_DIR}"

if [ -n "${TRUST_BACKUP_PASSPHRASE_FILE:-}" ] && [ -r "${TRUST_BACKUP_PASSPHRASE_FILE}" ]; then
  PASS_ARGS=(-pass "file:${TRUST_BACKUP_PASSPHRASE_FILE}")
elif [ -n "${TRUST_BACKUP_PASSPHRASE:-}" ]; then
  PASS_ARGS=(-pass "env:TRUST_BACKUP_PASSPHRASE")
else
  echo "ERROR: Set TRUST_BACKUP_PASSPHRASE_FILE or TRUST_BACKUP_PASSPHRASE for encrypted backups." >&2
  exit 1
fi

echo "[backup] Dumping ${POSTGRES_DB} from ${POSTGRES_CONTAINER}..."
docker exec -i "${POSTGRES_CONTAINER}" pg_dump -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" -Fc > "${RAW_DUMP}"

echo "[backup] Verifying dump archive structure..."
docker exec -i "${POSTGRES_CONTAINER}" pg_restore --list < "${RAW_DUMP}" > /dev/null

echo "[backup] Encrypting with AES-256-CBC (PBKDF2)..."
openssl enc -aes-256-cbc -salt -pbkdf2 -iter 200000 "${PASS_ARGS[@]}" -in "${RAW_DUMP}" -out "${ENC_DUMP}"
rm -f "${RAW_DUMP}"
chmod 600 "${ENC_DUMP}"

sha256sum "${ENC_DUMP}" > "${SHA_FILE}"
chmod 600 "${SHA_FILE}"

echo "[backup] Pruning backups older than ${RETENTION_DAYS} days..."
find "${BACKUP_DIR}" -type f \( -name "trust_*.dump.enc" -o -name "trust_*.dump.enc.sha256" \) -mtime +"${RETENTION_DAYS}" -delete

echo "[backup] Complete: ${ENC_DUMP}"
