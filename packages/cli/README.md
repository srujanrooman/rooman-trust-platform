# Rooman Trust Vault CLI (`rooman-vault`)

## Installation
```bash
pip install -e packages/sdk-python -e packages/cli
```

## Security Design
- Passwords and secrets are prompted interactively via `getpass` (never passed as CLI flags that leak into shell history).
- Session tokens are read from `ROOMAN_VAULT_TOKEN` / `ROOMAN_VAULT_API_KEY` or an ephemeral `0600` session file (`~/.rooman-vault-session`, deleted on `logout`).
- Revealed secrets are masked (`••••••••`) unless `--unmask` is explicitly passed.
