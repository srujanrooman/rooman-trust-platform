import { expect, test, type Page, type Route } from '@playwright/test'

interface MockState {
  role: 'builder' | 'reviewer' | 'vendor' | 'unpermitted' | 'other_tenant'
  forms: Record<string, Record<string, unknown>>
  submissions: Record<string, Record<string, unknown>>
  attachments: Record<string, Record<string, unknown>[]>
  comments?: Record<string, Record<string, unknown>[]>
}

const USERS = {
  builder: {
    user: {
      id: 'u-builder',
      email: 'builder@acme.test',
      display_name: 'Builder',
      email_verified: true,
    },
    tenant: { id: 't1', name: 'Acme', slug: 'acme' },
    roles: ['tenant_admin'],
    permissions: ['form.build', 'form.read', 'form.submit', 'form.review'],
    is_platform_admin: false,
  },
  reviewer: {
    user: {
      id: 'u-reviewer',
      email: 'rev@acme.test',
      display_name: 'Reviewer',
      email_verified: true,
    },
    tenant: { id: 't1', name: 'Acme', slug: 'acme' },
    roles: ['compliance_officer'],
    permissions: ['form.read', 'form.review'],
    is_platform_admin: false,
  },
  vendor: {
    user: {
      id: 'u-vendor',
      email: 'vendor@globex.test',
      display_name: 'Vendor',
      email_verified: true,
    },
    tenant: { id: 't1', name: 'Acme', slug: 'acme' },
    roles: ['external_vendor'],
    permissions: ['form.submit'],
    is_platform_admin: false,
  },
  unpermitted: {
    user: { id: 'u-none', email: 'none@acme.test', display_name: 'None', email_verified: true },
    tenant: { id: 't1', name: 'Acme', slug: 'acme' },
    roles: [],
    permissions: [],
    is_platform_admin: false,
  },
  other_tenant: {
    user: { id: 'u-b', email: 'b@other.test', display_name: 'TenantB', email_verified: true },
    tenant: { id: 't2', name: 'Other Org', slug: 'other' },
    roles: ['tenant_admin'],
    permissions: ['form.build', 'form.read', 'form.submit', 'form.review'],
    is_platform_admin: false,
  },
} as const

function jsonRoute(route: Route, body: unknown, status = 200) {
  return route.fulfill({
    status,
    contentType: 'application/json',
    body: JSON.stringify(body),
  })
}

async function installFormsApiMock(page: Page, state: MockState) {
  let seq = 10
  await page.route('**/api/v1/**', async (route) => {
    const req = route.request()
    const url = new URL(req.url())
    const path = url.pathname
    const method = req.method()

    if (path === '/api/v1/auth/refresh') {
      return jsonRoute(route, {
        access_token: 'e2e-token',
        expires_in: 900,
        tenant_id: USERS[state.role].tenant.id,
        organizations: [],
      })
    }
    if (path === '/api/v1/auth/me') {
      return jsonRoute(route, USERS[state.role])
    }
    if (path === '/api/v1/meta') {
      return jsonRoute(route, { service: 'rooman-trust-api', version: '0.1.0', environment: 'e2e' })
    }

    // Tenant isolation simulation for other_tenant
    if (state.role === 'other_tenant') {
      if (path === '/api/v1/forms' || path === '/api/v1/form-submissions') {
        return jsonRoute(route, { items: [] })
      }
      return jsonRoute(route, { title: 'Not found', code: 'NOT_FOUND' }, 404)
    }

    if (path === '/api/v1/forms' && method === 'GET') {
      const items = Object.values(state.forms).filter((f) =>
        state.role === 'vendor'
          ? f.status === 'published' && (f.audience === 'external' || f.audience === 'both')
          : true,
      )
      return jsonRoute(route, { items })
    }

    if (path === '/api/v1/forms' && method === 'POST') {
      const body = JSON.parse(req.postData() ?? '{}') as Record<string, unknown>
      const fid = `f-${++seq}`
      const vid = `v-${++seq}`
      const created = {
        id: fid,
        key: body.key,
        title: body.title,
        description: body.description ?? null,
        category: body.category ?? 'general',
        audience: body.audience ?? 'internal',
        is_template: Boolean(body.is_template),
        status: 'draft',
        current_version_no: 1,
        current_version_id: vid,
        created_at: '2026-12-06T00:00:00Z',
        updated_at: '2026-12-06T00:00:00Z',
        versions: [
          {
            id: vid,
            form_id: fid,
            version_no: 1,
            schema: body.schema,
            immutable: false,
            published_by: null,
            published_at: null,
            created_at: '2026-12-06T00:00:00Z',
          },
        ],
      }
      state.forms[fid] = created
      return jsonRoute(route, created, 201)
    }

    const formMatch = /^\/api\/v1\/forms\/([^/]+)$/.exec(path)
    if (formMatch && method === 'GET') {
      const f = state.forms[formMatch[1]!]
      return f ? jsonRoute(route, f) : jsonRoute(route, { title: 'Not found' }, 404)
    }

    const draftMatch = /^\/api\/v1\/forms\/([^/]+)\/draft$/.exec(path)
    if (draftMatch && method === 'PUT') {
      const f = state.forms[draftMatch[1]!]
      if (!f) return jsonRoute(route, { title: 'Not found' }, 404)
      const body = JSON.parse(req.postData() ?? '{}') as { schema: unknown }
      const versions = f.versions as Record<string, unknown>[]
      const cur = versions.find((v) => v.version_no === f.current_version_no)!
      cur.schema = body.schema
      return jsonRoute(route, cur)
    }

    const pubMatch = /^\/api\/v1\/forms\/([^/]+)\/publish$/.exec(path)
    if (pubMatch && method === 'POST') {
      const f = state.forms[pubMatch[1]!]
      if (!f) return jsonRoute(route, { title: 'Not found' }, 404)
      const versions = f.versions as Record<string, unknown>[]
      const cur = versions.find((v) => v.version_no === f.current_version_no)!
      cur.immutable = true
      cur.published_at = '2026-12-06T00:05:00Z'
      f.status = 'published'
      return jsonRoute(route, { ...f, published_version: cur })
    }

    const subCreateMatch = /^\/api\/v1\/forms\/([^/]+)\/submissions$/.exec(path)
    if (subCreateMatch && method === 'POST') {
      const f = state.forms[subCreateMatch[1]!]
      if (!f) return jsonRoute(route, { title: 'Not found' }, 404)
      const body = JSON.parse(req.postData() ?? '{}') as { answers?: Record<string, unknown> }
      const sid = `s-${++seq}`
      const sub = {
        id: sid,
        tenant_id: 't1',
        form_id: f.id,
        form_version_id: f.current_version_id,
        submitter_id: USERS[state.role].user.id,
        vendor_id: state.role === 'vendor' ? 'v-globex' : null,
        status: 'draft',
        answers: body.answers ?? {},
        submitted_at: null,
        decided_by: null,
        decided_at: null,
        created_at: '2026-12-06T00:10:00Z',
        updated_at: '2026-12-06T00:10:00Z',
        history: [
          {
            id: `h-${++seq}`,
            submission_id: sid,
            from_status: null,
            to_status: 'draft',
            actor_id: USERS[state.role].user.id,
            actor_kind: 'human',
            reason: null,
            created_at: '2026-12-06T00:10:00Z',
          },
        ],
      }
      state.submissions[sid] = sub
      state.attachments[sid] = []
      return jsonRoute(route, sub, 201)
    }

    if (path === '/api/v1/form-submissions' && method === 'GET') {
      const items = Object.values(state.submissions).filter((s) =>
        state.role === 'vendor' ? s.vendor_id === 'v-globex' : true,
      )
      return jsonRoute(route, { items })
    }

    const subGetMatch = /^\/api\/v1\/form-submissions\/([^/]+)$/.exec(path)
    if (subGetMatch && method === 'GET') {
      const s = state.submissions[subGetMatch[1]!]
      return s ? jsonRoute(route, s) : jsonRoute(route, { title: 'Not found' }, 404)
    }

    const subDraftMatch = /^\/api\/v1\/form-submissions\/([^/]+)\/draft$/.exec(path)
    if (subDraftMatch && method === 'PUT') {
      const s = state.submissions[subDraftMatch[1]!]
      if (!s) return jsonRoute(route, { title: 'Not found' }, 404)
      const body = JSON.parse(req.postData() ?? '{}') as { answers: Record<string, unknown> }
      s.answers = body.answers
      return jsonRoute(route, s)
    }

    const subSubmitMatch = /^\/api\/v1\/form-submissions\/([^/]+)\/submit$/.exec(path)
    if (subSubmitMatch && method === 'POST') {
      const s = state.submissions[subSubmitMatch[1]!]
      if (!s) return jsonRoute(route, { title: 'Not found' }, 404)
      const body = JSON.parse(req.postData() ?? '{}') as { answers?: Record<string, unknown> }
      if (body.answers) s.answers = body.answers
      const prev = s.status
      s.status = 'submitted'
      s.submitted_at = '2026-12-06T00:15:00Z'
      ;(s.history as Record<string, unknown>[]).push({
        id: `h-${++seq}`,
        submission_id: s.id,
        from_status: prev,
        to_status: 'submitted',
        actor_id: USERS[state.role].user.id,
        actor_kind: 'human',
        reason: null,
        created_at: '2026-12-06T00:15:00Z',
      })
      return jsonRoute(route, s)
    }

    const subRevMatch = /^\/api\/v1\/form-submissions\/([^/]+)\/review$/.exec(path)
    if (subRevMatch && method === 'POST') {
      const s = state.submissions[subRevMatch[1]!]
      if (!s) return jsonRoute(route, { title: 'Not found' }, 404)
      const body = JSON.parse(req.postData() ?? '{}') as { decision: string; reason?: string }
      s.status = body.decision
      s.decided_by = USERS[state.role].user.id
      s.decided_at = '2026-12-06T00:20:00Z'
      ;(s.history as Record<string, unknown>[]).push({
        id: `h-${++seq}`,
        submission_id: s.id,
        from_status: 'submitted',
        to_status: body.decision,
        actor_id: USERS[state.role].user.id,
        actor_kind: 'human',
        reason: body.reason ?? null,
        created_at: '2026-12-06T00:20:00Z',
      })
      return jsonRoute(route, s)
    }

    const attMatch = /^\/api\/v1\/form-submissions\/([^/]+)\/attachments$/.exec(path)
    if (attMatch && method === 'GET') {
      return jsonRoute(route, { items: state.attachments[attMatch[1]!] ?? [] })
    }
    if (attMatch && method === 'POST') {
      const sid = attMatch[1]!
      const att = {
        id: `a-${++seq}`,
        submission_id: sid,
        field_key: 'soc2_pdf',
        filename: 'soc2.pdf',
        content_type: 'application/pdf',
        size_bytes: 12,
        sha256: 'deadbeef',
        status: 'released',
        scan_result: 'no signature matched',
        uploaded_by: USERS[state.role].user.id,
        created_at: '2026-12-06T00:12:00Z',
      }
      state.attachments[sid] = [...(state.attachments[sid] ?? []), att]
      return jsonRoute(route, att, 201)
    }

    const commentsMatch = /^\/api\/v1\/form-submissions\/([^/]+)\/comments$/.exec(path)
    if (commentsMatch && method === 'GET') {
      const sid = commentsMatch[1]!
      if (!state.submissions[sid]) return jsonRoute(route, { title: 'Not found' }, 404)
      return jsonRoute(route, { items: state.comments?.[sid] ?? [] })
    }
    if (commentsMatch && method === 'POST') {
      const sid = commentsMatch[1]!
      if (!state.submissions[sid]) return jsonRoute(route, { title: 'Not found' }, 404)
      const body = JSON.parse(req.postData() ?? '{}') as { body: string; is_internal?: boolean }
      const comment = {
        id: `c-${++seq}`,
        submission_id: sid,
        author_id: USERS[state.role].user.id,
        body: body.body,
        is_internal: body.is_internal ?? true,
        created_at: '2026-12-06T00:16:00Z',
      }
      state.comments ??= {}
      state.comments[sid] = [...(state.comments[sid] ?? []), comment]
      return jsonRoute(route, comment, 201)
    }

    return jsonRoute(route, { title: 'Not found' }, 404)
  })
}

test('full Forms E2E journeys: build/publish, vendor submit/attachment, review accept/return/reject, authz, isolation & responsive', async ({
  page,
}) => {
  const consoleErrors: string[] = []
  const pageErrors: string[] = []
  page.on('console', (msg) => {
    if (msg.type() === 'error') consoleErrors.push(msg.text())
  })
  page.on('pageerror', (err) => pageErrors.push(err.message))

  const state: MockState = { role: 'builder', forms: {}, submissions: {}, attachments: {} }
  await installFormsApiMock(page, state)

  // 1. Builder creates a form, adds a file field, saves draft, publishes, and opens published form
  await page.setViewportSize({ width: 1280, height: 800 })
  await page.goto('/forms')
  await page.getByRole('button', { name: 'New Form' }).click()
  await page.getByLabel('Key').fill('vendor_kyc')
  await page.getByLabel('Title').fill('Vendor KYC')
  await page.getByLabel('Audience').selectOption('external')
  await page.getByRole('button', { name: 'Create Form', exact: true }).click()

  await expect(page.getByRole('heading', { name: 'Vendor KYC' })).toBeVisible()
  await page.getByRole('button', { name: 'Add Field' }).click()
  await page.getByLabel('Field 1.2 key').fill('soc2_pdf')
  await page.getByLabel('Field 1.2 label').fill('SOC2 PDF')
  await page.getByLabel('Field 1.2 type').selectOption('file')
  await page.getByRole('button', { name: 'Save Draft' }).click()
  await expect(page.getByRole('status')).toContainText('Saved draft version v1')

  await page.getByRole('button', { name: 'Publish' }).click()
  await page.getByRole('button', { name: 'Confirm Publish' }).click()
  await expect(page.getByRole('status')).toContainText('Published v1')

  // 2. External vendor fills published form, saves draft, uploads attachment, and submits
  state.role = 'vendor'
  await page.goto('/forms')
  await expect(page.getByRole('button', { name: 'New Form' })).toHaveCount(0)
  await page.getByRole('link', { name: 'Fill Form' }).click()
  await page.getByLabel(/Summary/).fill('Globex Corp')
  await page.getByRole('button', { name: 'Save Draft' }).click()
  await expect(page.getByRole('status')).toContainText('Saved draft submission')

  await page.getByLabel(/SOC2 PDF/).setInputFiles({
    name: 'soc2.pdf',
    mimeType: 'application/pdf',
    buffer: Buffer.from('%PDF-1.4\n%%EOF'),
  })
  await expect(page.getByText('released', { exact: true })).toBeVisible()
  await page.getByRole('button', { name: 'Submit Form' }).click()
  await expect(page.getByRole('heading', { name: 'Lifecycle History' })).toBeVisible()

  // 3. Reviewer opens inbox, views submission detail, and accepts
  state.role = 'reviewer'
  await page.goto('/form-submissions')
  await page.getByRole('link', { name: 'Open' }).click()
  await page.getByRole('button', { name: 'Accept' }).click()
  await expect(page.getByRole('status')).toContainText('accepted')

  // 4. Vendor submits a second form -> Reviewer returns for changes -> Vendor edits & resubmits
  state.role = 'vendor'
  await page.goto('/forms')
  await page.getByRole('link', { name: 'Fill Form' }).click()
  await page.getByLabel(/Summary/).fill('Draft Two')
  await page.getByRole('button', { name: 'Submit Form' }).click()
  await expect(page.getByRole('heading', { name: 'Lifecycle History' })).toBeVisible()
  const secondSubUrl = page.url()

  state.role = 'reviewer'
  await page.goto(secondSubUrl)
  await page.getByLabel(/Reason/).fill('Clarify entity')
  await page.getByRole('button', { name: 'Return for Changes' }).click()
  await expect(page.getByRole('status')).toContainText('returned_for_changes')

  state.role = 'vendor'
  await page.goto(secondSubUrl)
  await page.getByRole('link', { name: 'Edit & Resubmit' }).click()
  await page.getByLabel(/Summary/).fill('Draft Two Updated')
  await page.getByRole('button', { name: 'Submit Form' }).click()
  await expect(page.getByRole('heading', { name: 'Lifecycle History' })).toBeVisible()

  // 5. Reviewer rejects with mandatory reason
  state.role = 'reviewer'
  await page.goto(secondSubUrl)
  await page.getByRole('button', { name: 'Reject' }).click()
  await expect(page.getByRole('alert')).toContainText(/reason is required/i)
  await page.getByLabel(/Reason/).fill('Incomplete')
  await page.getByRole('button', { name: 'Reject' }).click()
  await expect(page.getByRole('status')).toContainText('rejected')

  // 6. Unauthorized user cannot see Forms nav or access /forms
  state.role = 'unpermitted'
  await page.goto('/forms')
  await expect(page.getByRole('alert')).toContainText(/do not have permission/i)
  await expect(page.getByRole('link', { name: 'Forms' })).toHaveCount(0)

  // Main journeys 1-6 must produce zero console errors.
  expect(consoleErrors).toEqual([])

  // 7. Cross-tenant isolation + tablet/mobile responsive & keyboard focus check
  state.role = 'other_tenant'
  await page.setViewportSize({ width: 768, height: 1024 })
  await page.goto('/forms')
  await expect(page.getByText('No forms found.')).toBeVisible()

  await page.setViewportSize({ width: 375, height: 812 })
  await page.goto(secondSubUrl)
  await expect(page.getByRole('alert')).toBeVisible()
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth > window.innerWidth,
  )
  expect(overflow).toBe(false)

  await page.keyboard.press('Tab')
  const hasFocus = await page.evaluate(() => document.activeElement !== document.body)
  expect(hasFocus).toBe(true)

  // Only expected 404 resource messages from the intentional cross-tenant isolation probe may appear.
  expect(consoleErrors.filter((m) => !m.includes('status of 404'))).toEqual([])
  expect(pageErrors).toEqual([])
})
