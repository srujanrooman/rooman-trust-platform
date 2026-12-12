# Rooman Trust Vault Python SDK (`rooman-vault-sdk`)

## Installation
```bash
pip install -e packages/sdk-python
```

## Example
```python
from rooman_vault_sdk import RoomanVaultClient

client = RoomanVaultClient("https://trust.rooman.internal")
client.login("alice@rooman.test", "your-password")
items = client.list_items()
```
