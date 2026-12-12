# Rooman Trust Vault Kubernetes Integration

Synchronizes namespace-authorized Vault secrets into Kubernetes Secrets using a scoped `vault.workload_sync` API key (`POST /api/v1/integrations/vault/sync-secret`).

## Security Notes
- Only Vault items tagged `k8s-ns:<namespace>` or `workload:<workload_name>` can be synced.
- Controller logs never include secret values.
- **Important:** Kubernetes `Secret` objects are base64-encoded in etcd by default; at-rest encryption in Kubernetes requires enabling Kubernetes `EncryptionConfiguration` on the cluster API server.
