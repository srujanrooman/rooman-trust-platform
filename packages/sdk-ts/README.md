# Rooman Trust Vault TypeScript SDK (`@rooman-trust/vault-sdk`)

## Installation
```bash
npm install @rooman-trust/vault-sdk
```

## Example
```ts
import { RoomanVaultClient } from '@rooman-trust/vault-sdk'

const client = new RoomanVaultClient('https://trust.rooman.internal')
await client.login('alice@rooman.test', 'your-password')
const items = await client.listItems()
```
