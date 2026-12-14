# Rooman Key Management — Self-Hosted Vault Transit Operations

## 1. Architecture & Configuration
- **Config:** [vault.hcl](file:///infrastructure/vault/vault.hcl) (Raft integrated storage, internal TLS listener on `:8200`, Prometheus telemetry).
- **App Policy:** [rooman-trust-app.hcl](file:///infrastructure/vault/policies/rooman-trust-app.hcl) (least-privilege `transit/encrypt`, `transit/decrypt`, `transit/rewrap`, `transit/keys/*/rotate`, denying `sys/*`).
- **App Environment:**
  - `TRUST_VAULT_KMS_PROVIDER=hashicorp_transit`
  - `TRUST_VAULT_TRANSIT_URL=https://vault.internal:8200`
  - `TRUST_VAULT_TRANSIT_MOUNT=transit`
  - `TRUST_VAULT_TRANSIT_KEY_PREFIX=rooman-`
  - `TRUST_VAULT_TRANSIT_TOKEN=<app-role-or-scoped-token>` (injected via secret manager/runtime env; never committed)

## 2. Initialization & Unseal
1. Initialize Vault once (`vault operator init -key-shares=5 -key-threshold=3`).
2. Store unseal keys and initial root token offline in separate Rooman IT custody; revoke/drop root token after provisioning the `rooman-trust-app` policy and AppRole/token.
3. Unseal nodes after any restart (`vault operator unseal` x3).

## 3. Key Rotation & Rewrap
- Trigger rotation per tenant key ring: `POST /v1/transit/keys/rooman-<tenant_id>/rotate` (or via Rooman Trust Vault admin rotation job).
- Historical ciphertext versions (`vault:v1:...`) remain decryptable; run `transit/rewrap` batches to upgrade older ciphertexts to the latest key version.

## 4. Encrypted Raft Snapshots & Recovery
- Take regular Raft snapshots: `vault operator raft snapshot save /backups/vault-$(date +%F).snap`.
- Encrypt snapshots at rest before off-box archival (e.g., GPG/age with Rooman IT offline recovery keys).
- Test restore periodically on an isolated staging node (`vault operator raft snapshot restore`).

## 5. Full-Stack Backup & Restore Dependencies
1. **PostgreSQL Roles & Ownership:** `pg_dump` alone does not dump cluster roles (`trust_app`, `trust_owner`). Back up roles with `pg_dumpall --roles-only` (as a PostgreSQL superuser) or ensure `trust_app` and `trust_owner` exist **before** restoring `pg_dump` with `psql -v ON_ERROR_STOP=1`.
2. **Alembic Migrations:** Verify `alembic_version` matches the deployed application revision (`0018` head for Vault Slices 1–6) and run `alembic upgrade head` with `DATABASE_OWNER_URL` before starting `api` and `worker`.
3. **Encryption Keys (Vault Transit):** Vault Transit KEKs (`transit/backup/<key>` or Raft snapshots) must be restored and unsealed **before** any Vault secret reveal, rotation, or Forms encrypted field decryption can succeed.
4. **Object Storage (MinIO) & Messaging (RabbitMQ):** Restore MinIO buckets (`trust-documents`) before serving document/contract downloads; RabbitMQ queues and DLQs (`trust.contracts`, `trust.forms`, `trust.bootstrap`) are re-declared idempotently by `python -m trust.workers` and drained from PostgreSQL `outbox_event`.
