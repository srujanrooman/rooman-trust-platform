# Rooman Key Management — Self-Hosted Vault Transit Operations

## 1. Architecture & Configuration
- **Config:** [vault.hcl](file:///infrastructure/vault/vault.hcl) (single-node Raft) and [vault-ha-1.hcl](file:///infrastructure/vault/vault-ha-1.hcl) / `vault-ha-2.hcl` / `vault-ha-3.hcl` (3-node Raft HA with `retry_join`, internal TLS on `:8200`, cluster `:8201`, Prometheus telemetry).
- **App Policy:** [rooman-trust-app.hcl](file:///infrastructure/vault/policies/rooman-trust-app.hcl) (least-privilege `transit/encrypt`, `transit/decrypt`, `transit/rewrap`, `transit/keys/*/rotate`, denying `sys/*`).
- **App Environment:**
  - `TRUST_VAULT_KMS_PROVIDER=hashicorp_transit`
  - `TRUST_VAULT_TRANSIT_ADDR=https://vault.internal:8200`
  - `TRUST_VAULT_TRANSIT_MOUNT=transit`
  - `TRUST_VAULT_KMS_KEY_ID=rooman-trust-vault`
  - `TRUST_VAULT_TRANSIT_CA_CERT=/etc/ssl/certs/vault-ca.crt`
  - `TRUST_VAULT_TRANSIT_TOKEN=<app-role-or-scoped-token>` (injected via secret manager/runtime env; never committed)

## 2. Initialization, Unseal & HA Recovery
1. Initialize Vault once on node 1 (`vault operator init -key-shares=5 -key-threshold=3`, or configure auto-unseal via cloud KMS/Transit in production).
2. Store unseal keys and initial root token offline in separate Rooman IT custody; revoke/drop root token after provisioning the `rooman-trust-app` policy and AppRole/scoped token.
3. Unseal each Raft node after any restart (`vault operator unseal` x3 per node).
4. **HA Failover & Node Recovery:** In 3-node Raft HA (`vault-ha-1..3`), loss of 1 node preserves quorum and triggers automatic leader election among the remaining 2 unsealed nodes. When the failed node restarts, unseal it (`vault operator unseal` x3) and verify `vault operator raft list-peers` shows all 3 nodes healthy.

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
