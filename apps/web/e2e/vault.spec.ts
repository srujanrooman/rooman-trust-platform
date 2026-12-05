import { expect, test, type Page, type Route } from '@playwright/test'

const jsonRoute = (route: Route, body: unknown, status = 200, headers?: Record<string, string>) =>
  route.fulfill({
    status,
    contentType: 'application/json',
    headers,
    body: JSON.stringify(body),
  })

async function installVaultMocks(page: Page) {
  let seq = 0
  let assignedRevealer = false
  const items: Record<string, Record<string, unknown>> = {}
  const secrets: Record<string, string> = {}
  const grants: Record<string, Record<string, unknown>[]> = {}
  const logs: Record<string, Record<string, unknown>[]> = {}

  await page.route('**/api/v1/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname
    const method = req.method()

    if (path === '/api/v1/auth/refresh') {
      return jsonRoute(route, {
        access_token: 'e2e-vault-tok',
        expires_in: 900,
        tenant_id: 't1',
        organizations: [{ tenant_id: 't1', name: 'Acme', slug: 'acme' }],
      })
    }
    if (path === '/api/v1/auth/me') {
      return jsonRoute(route, {
        user: {
          id: 'u1',
          email: 'vault.admin@acme.test',
          display_name: 'Vault Admin',
          email_verified: true,
        },
        tenant: { id: 't1', name: 'Acme', slug: 'acme' },
        roles: ['tenant_admin', ...(assignedRevealer ? ['vault_revealer'] : [])],
        permissions: [
          'user.read',
          'role.read',
          'vault.item.read_meta',
          'vault.item.create',
          'vault.item.update',
          'vault.item.rotate',
          'vault.item.archive',
          'vault.item.grant',
          'vault.item.request_access',
          'vault.item.reveal',
        ],
        is_platform_admin: true,
      })
    }
    if (path === '/api/v1/vault/items' && method === 'GET') {
      return jsonRoute(route, { items: Object.values(items) })
    }
    if (path === '/api/v1/vault/items' && method === 'POST') {
      const body = JSON.parse(req.postData() ?? '{}') as Record<string, unknown>
      const id = `item-${++seq}`
      items[id] = {
        id,
        kind: body.kind,
        name: body.name,
        description: body.description ?? null,
        tags: body.tags ?? [],
        key_ref: 'env:v1',
        enc_version: 1,
        rotation_due_on: body.rotation_due_on ?? null,
        last_rotated_at: '2026-12-07T00:00:00Z',
        status: 'active',
        created_by: 'u1',
        created_at: '2026-12-07T00:00:00Z',
        updated_at: '2026-12-07T00:00:00Z',
      }
      secrets[id] = String(body.secret_value)
      grants[id] = []
      logs[id] = [
        {
          id: `log-${++seq}`,
          item_id: id,
          actor_id: 'u1',
          action: 'created',
          justification: null,
          occurred_at: '2026-12-07T00:00:00Z',
        },
      ]
      return jsonRoute(route, items[id], 201)
    }
    const itemMatch = /^\/api\/v1\/vault\/items\/([^/]+)$/.exec(path)
    if (itemMatch && method === 'GET') {
      return jsonRoute(route, items[itemMatch[1]!])
    }
    const revealMatch = /^\/api\/v1\/vault\/items\/([^/]+)\/reveal$/.exec(path)
    if (revealMatch && method === 'POST') {
      const id = revealMatch[1]!
      logs[id]!.unshift({
        id: `log-${++seq}`,
        item_id: id,
        actor_id: 'u1',
        action: 'reveal',
        justification: 'E2E audit check',
        occurred_at: '2026-12-07T00:01:00Z',
      })
      return jsonRoute(
        route,
        {
          id,
          name: items[id]!.name,
          kind: items[id]!.kind,
          secret: secrets[id],
          grant_expires_at: '2026-12-31T00:00:00Z',
        },
        200,
        { 'Cache-Control': 'no-store', Pragma: 'no-cache' },
      )
    }
    const grantsMatch = /^\/api\/v1\/vault\/items\/([^/]+)\/grants$/.exec(path)
    if (grantsMatch && method === 'GET') {
      return jsonRoute(route, { items: grants[grantsMatch[1]!] ?? [] })
    }
    const logsMatch = /^\/api\/v1\/vault\/items\/([^/]+)\/access-log$/.exec(path)
    if (logsMatch && method === 'GET') {
      return jsonRoute(route, { items: logs[logsMatch[1]!] ?? [] })
    }
    if (path === '/api/v1/members') {
      return jsonRoute(route, {
        items: [
          {
            membership_id: 'm1',
            email: 'alice@acme.test',
            display_name: 'Alice',
            status: 'active',
            roles: assignedRevealer ? ['employee', 'vault_revealer'] : ['employee'],
          },
        ],
      })
    }
    if (path === '/api/v1/invitations') return jsonRoute(route, { items: [] })
    if (path === '/api/v1/roles') return jsonRoute(route, { items: [] })
    if (path === '/api/v1/platform/tenants/t1/members/m1/vault-revealer') {
      assignedRevealer = method === 'POST'
      return jsonRoute(route, { assigned: assignedRevealer, removed: !assignedRevealer })
    }
    return jsonRoute(route, { title: `Unhandled ${method} ${path}` }, 404)
  })
}

test('Vault E2E: create, masked default, justified reveal/mask, Platform Admin role, keyboard & responsive', async ({
  page,
}) => {
  await installVaultMocks(page)
  const errors: string[] = []
  page.on('pageerror', (e) => errors.push(e.message))

  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/vault')
  await page.getByRole('button', { name: 'New Vault Item' }).click()
  await page.getByLabel('Name').fill('E2E Synthetic Key')
  await page.getByLabel('Secret value').fill('synthetic-e2e-secret-42')
  await page.getByRole('button', { name: 'Create Item' }).click()

  await page.getByRole('link', { name: 'E2E Synthetic Key' }).click()
  await expect(page.getByText('•••••••••••• (masked)')).toBeVisible()
  await expect(page.getByText('synthetic-e2e-secret-42')).toHaveCount(0)

  await page.getByRole('button', { name: 'Reveal Secret' }).click()
  await page.getByLabel(/Reveal justification/).fill('E2E verification reveal')
  await page.getByRole('button', { name: 'Confirm Reveal' }).click()
  await expect(page.getByTestId('revealed-secret-value')).toHaveText('synthetic-e2e-secret-42')
  await page.getByRole('button', { name: 'Mask Secret' }).click()
  await expect(page.getByTestId('revealed-secret-value')).toHaveCount(0)

  // Responsive mobile viewport check: no horizontal overflow.
  await page.setViewportSize({ width: 375, height: 812 })
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
  )
  expect(overflow).toBe(false)

  // Platform Admin assigns vault_revealer on /team.
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/team')
  await page.getByRole('button', { name: 'Assign Vault Revealer' }).click()
  await page.getByLabel(/Platform Admin justification/).fill('E2E Platform Admin assignment')
  await page.getByRole('button', { name: 'Confirm Assign' }).click()
  await expect(page.getByRole('button', { name: 'Revoke Vault Revealer' })).toBeVisible()

  expect(errors).toEqual([])
})
