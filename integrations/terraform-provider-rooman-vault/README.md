# Terraform Provider for Rooman Trust Vault

## Resources
- `roomanvault_policy`
- `roomanvault_group`
- `roomanvault_siem_subscription` (`secret_hmac` marked `Sensitive: true`)
- `roomanvault_api_key` (`api_key` marked `Sensitive: true`)

## Security & State Note
- Sensitive attributes (`token`, `secret_hmac`, `api_key`) are marked `Sensitive: true`.
- Terraform stores computed attributes in state unless write-only/ephemeral attributes are used in Terraform 1.11+. Always use an encrypted remote state backend (e.g. encrypted S3/MinIO or KMS-encrypted state) and rotate/revoke keys via `terraform destroy`.
- **Build note:** Requires Go 1.22+ (`go build -o terraform-provider-rooman-vault`).
