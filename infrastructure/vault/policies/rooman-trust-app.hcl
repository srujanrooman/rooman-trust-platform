# Least-privilege HashiCorp Vault policy for the Rooman Trust API & Worker.
# Grants only Transit envelope encryption/decryption/rewrap/rotation on tenant-key rings.

path "transit/encrypt/rooman-*" {
  capabilities = ["update"]
}

path "transit/decrypt/rooman-*" {
  capabilities = ["update"]
}

path "transit/rewrap/rooman-*" {
  capabilities = ["update"]
}

path "transit/keys/rooman-*" {
  capabilities = ["read", "create", "update"]
}

path "transit/keys/rooman-*/rotate" {
  capabilities = ["update"]
}

# Explicitly deny destructive key deletion and system seal/unseal operations.
path "transit/keys/rooman-*/config" {
  capabilities = ["read"]
}

path "sys/*" {
  capabilities = ["deny"]
}
