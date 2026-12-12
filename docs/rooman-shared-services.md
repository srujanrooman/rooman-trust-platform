# Rooman Shared Services Architecture

Rooman Trust operates on Rooman-controlled infrastructure with reusable internal services and minimal mandatory third-party SaaS dependencies.

## 1. Internal Shared Services Inventory

| Service | Code / Config | Purpose | Optional External Fallback |
|---|---|---|---|
| **Rooman AI (Ollama)** | `trust.modules.trust_ai.providers.OllamaProvider` | Primary private LLM inference (`/api/tags`, `/api/chat`) restricted to loopback/private network in production | `ApprovedCloudProvider` (OpenAI / Anthropic, disabled by default) |
| **Rooman Sign** | `trust.platform.sign` (`/api/v1/sign/*`), `RoomanSignAdapter` | Reusable internal Simple Electronic Signature service (Email OTP + typed/drawn consent, SHA-256 hashes, hash-chained audit log, signed PDF + evidence report) | `WebhookHttpSignatureAdapter` (optional external e-sign) |
| **Rooman Key Management** | `trust.modules.vault`, `infrastructure/vault/` | Self-hosted HashiCorp Vault Transit envelope encryption & key rotation | `EnvVaultKeyProvider` (dev/test only) |
| **Rooman Mail** | `trust.platform.identity.mailer.SmtpMailer` | Internal SMTP relay with STARTTLS / `SMTP_SSL`, bounded retries, and bounce classification | `FileMailer` / `LogMailer` (dev only) |
| **Rooman Monitoring** | `infrastructure/monitoring/` | Internal-only Prometheus, Alertmanager (Rooman SMTP), and Grafana | None |
| **Rooman Storage & Queue** | `docker-compose.yml` | Self-hosted MinIO (S3-compatible), PostgreSQL (RLS), RabbitMQ | Any S3-compatible store |

## 2. Signature Assurance Boundary (Rooman Sign)
Rooman Sign provides **Simple Electronic Signature** (`simple_electronic_signature`: Email OTP verification + typed/drawn signature + explicit signer consent + tamper-evident SHA-256 hash chain). It is **not** Aadhaar eSign or a licensed Digital Signature Certificate (DSC).
