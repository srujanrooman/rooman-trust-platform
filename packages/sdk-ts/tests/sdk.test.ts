import { describe, expect, it, vi } from 'vitest'
import { RoomanVaultClient, RoomanVaultError } from '../src/index'

describe('@rooman-trust/vault-sdk', () => {
  it('authenticates, lists items, reveals secret, and surfaces RoomanVaultError', async () => {
    const fetchMock = vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
      const u = typeof url === 'string' ? url : url.toString()
      if (u.endsWith('/api/v1/auth/login')) {
        return new Response(JSON.stringify({ access_token: 'tok_ts', tenant_id: 't1' }), {
          status: 200,
        })
      }
      if (u.includes('/api/v1/vault/items?')) {
        return new Response(
          JSON.stringify({
            items: [{ id: 'i1', kind: 'api_key', name: 'SDK Key', description: null, tags: [], status: 'active', key_ref: 'local-v1' }],
          }),
          { status: 200 },
        )
      }
      if (u.endsWith('/api/v1/vault/items/i1/reveal')) {
        if ((init?.headers as Record<string, string>)?.Authorization !== 'Bearer tok_ts') {
          return new Response(JSON.stringify({ detail: 'unauthorized' }), { status: 401 })
        }
        return new Response(JSON.stringify({ secret: 'sdk_secret_val', key_ref: 'local-v1' }), {
          status: 200,
        })
      }
      return new Response(JSON.stringify({ detail: 'not found' }), { status: 404 })
    })

    const client = new RoomanVaultClient('https://trust.rooman.test', {
      fetchImpl: fetchMock as typeof fetch,
    })
    const loginRes = await client.login('alice@rooman.test', 'TestPass!123')
    expect(loginRes.tenant_id).toBe('t1')

    const listRes = await client.listItems()
    expect(listRes.items).toHaveLength(1)

    const revRes = await client.revealItem('i1', 'Automated SDK test')
    expect(revRes.secret).toBe('sdk_secret_val')

    await expect(client.getHealth()).rejects.toBeInstanceOf(RoomanVaultError)
  })
})
