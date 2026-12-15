# HashiCorp Vault Raft HA node 2 configuration (internal TLS).
ui = false
disable_mlock = true

storage "raft" {
  path    = "/vault/data"
  node_id = "rooman-vault-2"

  retry_join {
    leader_api_addr         = "https://vault-1:8200"
    leader_ca_cert_file     = "/vault/certs/ca.crt"
  }
  retry_join {
    leader_api_addr         = "https://vault-2:8200"
    leader_ca_cert_file     = "/vault/certs/ca.crt"
  }
  retry_join {
    leader_api_addr         = "https://vault-3:8200"
    leader_ca_cert_file     = "/vault/certs/ca.crt"
  }
}

listener "tcp" {
  address       = "0.0.0.0:8200"
  tls_disable   = false
  tls_cert_file = "/vault/certs/vault.crt"
  tls_key_file  = "/vault/certs/vault.key"
}

api_addr     = "https://vault-2:8200"
cluster_addr = "https://vault-2:8201"

telemetry {
  prometheus_retention_time = "24h"
  disable_hostname          = true
}
