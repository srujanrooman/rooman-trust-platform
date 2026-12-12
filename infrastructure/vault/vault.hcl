# Self-hosted HashiCorp Vault configuration for Rooman Trust (Raft integrated storage).
# Bind strictly to internal/private network interfaces; never expose publicly without TLS.

ui = false
disable_mlock = false

storage "raft" {
  path    = "/vault/data"
  node_id = "rooman-vault-1"
}

listener "tcp" {
  address       = "0.0.0.0:8200"
  tls_disable   = false
  tls_cert_file = "/vault/certs/vault.crt"
  tls_key_file  = "/vault/certs/vault.key"
}

api_addr     = "https://vault.internal:8200"
cluster_addr = "https://vault.internal:8201"

telemetry {
  prometheus_retention_time = "24h"
  disable_hostname          = true
}
