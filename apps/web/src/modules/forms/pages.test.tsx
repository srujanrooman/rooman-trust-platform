import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../../app/App'
import { setAccessToken } from '../../services/api'
import { AuthProvider } from '../../services/auth'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SESSION = { access_token: 'tok', expires_in: 900, tenant_id: 't1', organizations: [] }
const me = (permissions: string[], roles: string[] = []) => ({
  user: { id: 'u1', email: 'u@acme.test', display_name: 'User', email_verified: true },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles,
  permissions,
  is_platform_admin: false,
})

const FORM_SUMMARY = {
  id: 'f1',
  key: 'vendor_kyc',
  title: 'Vendor KYC',
  description: 'Onboarding intake',
  category: 'vendor',
  audience: 'external',
  is_template: true,
  status: 'draft',
  current_version_no: 1,
  current_version_id: 'v1',
  created_at: '2026-12-06T00:00:00Z',
  updated_at: '2026-12-06T00:00:00Z',
}

const FORM_DETAIL = {
  ...FORM_SUMMARY,
  versions: [
    {
      id: 'v1',
      form_id: 'f1',
      version_no: 1,
      immutable: false,
      published_by: null,
      published_at: null,
      created_at: '2026-12-06T00:00:00Z',
      schema: {
        sections: [
          {
            key: 'company',
            title: 'Company',
            fields: [
              { key: 'has_iso', label: 'Has ISO', type: 'boolean', required: false },
              {
                key: 'tax_id',
                label: 'Tax ID',
                type: 'text',
                visible_when: { field: 'has_iso', op: 'eq', value: true },
              },
            ],
          },
        ],
      },
    },
  ],
}

function stubApi(handlers: Record<string, (req?: RequestInit, url?: URL) => Response>) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input))
    const key = `${init?.method ?? 'GET'} ${url.pathname}`
    const handler = handlers[key] ?? handlers[url.pathname]
    return Promise.resolve(handler ? handler(init, url) : json({ title: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return render(
    <QueryClientProvider client={qc}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  )
}

beforeEach(() => setAccessToken(null))
afterEach(() => vi.unstubAllGlobals())

describe('Forms frontend (Substep 16.8a)', () => {
  it('hides Forms nav and blocks /forms when user lacks Forms permissions', async () => {
    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(me([])),
    })
    renderAt('/forms')
    expect(await screen.findByText(/do not have permission to view forms/i)).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Forms' })).not.toBeInTheDocument()
  })

  it('shows Forms nav for external vendor (form.submit) but hides builder actions', async () => {
    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(me(['form.submit'], ['external_vendor'])),
      'GET /api/v1/forms': () => json({ items: [{ ...FORM_SUMMARY, status: 'published' }] }),
    })
    renderAt('/forms')
    expect(await screen.findByRole('link', { name: 'Forms' })).toBeVisible()
    expect(await screen.findByText('Vendor KYC')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'New Form' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Clone' })).not.toBeInTheDocument()
  })

  it('handles list loading, error with retry, empty state, filters, create, and clone', async () => {
    let listCalls = 0
    const seenQueries: string[] = []
    let createPayload: Record<string, unknown> | null = null
    let clonePayload: Record<string, unknown> | null = null

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(me(['form.read', 'form.build'])),
      'GET /api/v1/forms': (_req, url) => {
        listCalls += 1
        if (url) seenQueries.push(url.search)
        if (listCalls === 1) return json({ title: 'Upstream timeout' }, 503)
        if (url?.searchParams.get('status') === 'published') return json({ items: [] })
        return json({ items: [FORM_SUMMARY] })
      },
      'POST /api/v1/forms': (req) => {
        createPayload = JSON.parse(String(req?.body)) as Record<string, unknown>
        return json({ ...FORM_DETAIL, id: 'f2', key: 'new_form', title: 'New Form' }, 201)
      },
      'POST /api/v1/forms/f1/clone': (req) => {
        clonePayload = JSON.parse(String(req?.body)) as Record<string, unknown>
        return json({ ...FORM_SUMMARY, id: 'f3', key: 'cloned_kyc', title: 'Cloned KYC' }, 201)
      },
      'GET /api/v1/forms/f2': () => json({ ...FORM_DETAIL, id: 'f2', title: 'New Form' }),
      'GET /api/v1/forms/f3': () => json({ ...FORM_DETAIL, id: 'f3', title: 'Cloned KYC' }),
    })

    const user = userEvent.setup()
    renderAt('/forms')
    expect(await screen.findByRole('alert')).toHaveTextContent('Upstream timeout')
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('Vendor KYC')).toBeVisible()

    // Clone template sends POST /api/v1/forms/f1/clone
    await user.click(screen.getByRole('button', { name: 'Clone' }))
    await user.clear(screen.getByLabelText('New Key'))
    await user.type(screen.getByLabelText('New Key'), 'cloned_kyc')
    await user.clear(screen.getByLabelText('New Title'))
    await user.type(screen.getByLabelText('New Title'), 'Cloned KYC')
    await user.click(screen.getByRole('button', { name: 'Confirm Clone' }))
    await waitFor(() =>
      expect(clonePayload).toMatchObject({ key: 'cloned_kyc', title: 'Cloned KYC' }),
    )

    // Navigate back and verify filters send status, category, is_template query params
    await user.click(await screen.findByRole('link', { name: '← Back to Forms' }))
    await user.selectOptions(screen.getByLabelText('Status'), 'published')
    await user.type(screen.getByLabelText('Category'), 'vendor')
    await user.selectOptions(screen.getByLabelText('Kind'), 'templates')
    expect(await screen.findByText('No forms found.')).toBeVisible()
    await waitFor(() =>
      expect(
        seenQueries.some(
          (q) =>
            q.includes('status=published') &&
            q.includes('category=vendor') &&
            q.includes('is_template=true'),
        ),
      ).toBe(true),
    )

    // Create form sends POST /api/v1/forms
    await user.click(screen.getByRole('button', { name: 'New Form' }))
    await user.type(screen.getByLabelText('Key'), 'new_form')
    await user.type(screen.getByLabelText('Title'), 'New Form')
    await user.click(screen.getByRole('button', { name: 'Create Form' }))
    await waitFor(() => expect(createPayload).toMatchObject({ key: 'new_form', title: 'New Form' }))
  })

  it('supports metadata update, field add/remove/type, boolean AST serialization, versions, archive, and 422/409 errors', async () => {
    let savedDraftBody: { schema?: { sections: { fields: Record<string, unknown>[] }[] } } | null =
      null
    let metaBody: Record<string, unknown> | null = null
    let newVersionCalls = 0
    let archived = false
    let failSaveWith422 = true

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(me(['form.read', 'form.build'])),
      'GET /api/v1/forms/f1': () =>
        json(archived ? { ...FORM_DETAIL, status: 'archived' } : FORM_DETAIL),
      'PATCH /api/v1/forms/f1': (req) => {
        metaBody = JSON.parse(String(req?.body)) as Record<string, unknown>
        return json({ ...FORM_SUMMARY, title: 'Updated KYC' })
      },
      'PUT /api/v1/forms/f1/draft': (req) => {
        if (failSaveWith422) {
          failSaveWith422 = false
          return json({ title: 'Validation failed', detail: 'duplicate field key' }, 422)
        }
        savedDraftBody = JSON.parse(String(req?.body)) as {
          schema?: { sections: { fields: Record<string, unknown>[] }[] }
        }
        return json(FORM_DETAIL.versions[0])
      },
      'POST /api/v1/forms/f1/versions': () => {
        newVersionCalls += 1
        return json({ ...FORM_DETAIL.versions[0], version_no: 2 }, 201)
      },
      'POST /api/v1/forms/f1/publish': () =>
        json({ title: 'Conflict', detail: 'this form version is already published' }, 409),
      'POST /api/v1/forms/f1/archive': () => {
        archived = true
        return json({ ...FORM_SUMMARY, status: 'archived' })
      },
    })

    const user = userEvent.setup()
    renderAt('/forms/f1')
    expect(await screen.findByRole('heading', { name: 'Vendor KYC' })).toBeVisible()

    // Save Metadata (PATCH)
    await user.clear(screen.getByLabelText('Title'))
    await user.type(screen.getByLabelText('Title'), 'Updated KYC')
    await user.click(screen.getByRole('button', { name: 'Save Metadata' }))
    await waitFor(() => expect(metaBody).toMatchObject({ title: 'Updated KYC' }))

    // Add field, change its type to number, then remove it; change boolean condition to false
    await user.click(screen.getByRole('button', { name: 'Add Field' }))
    expect(screen.getByLabelText('Field 1.3 key')).toBeVisible()
    await user.selectOptions(screen.getByLabelText('Field 1.3 type'), 'number')
    expect(screen.getByLabelText('Field 1.3 type')).toHaveValue('number')
    const removeButtons = screen.getAllByRole('button', { name: 'Remove' })
    await user.click(removeButtons[removeButtons.length - 1]!)
    expect(screen.queryByLabelText('Field 1.3 key')).not.toBeInTheDocument()

    await user.selectOptions(screen.getByLabelText('Visible when value 1'), 'false')

    // First Save Draft returns 422 and displays error alert
    await user.click(screen.getByRole('button', { name: 'Save Draft' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('duplicate field key')

    // Second Save Draft succeeds and serializes boolean false (not "false")
    await user.click(screen.getByRole('button', { name: 'Save Draft' }))
    await waitFor(() => expect(savedDraftBody).not.toBeNull())
    const fields = savedDraftBody!.schema!.sections[0]!.fields
    expect(fields[1]?.visible_when).toEqual({ field: 'has_iso', op: 'eq', value: false })

    // New Version (POST /versions)
    await user.click(screen.getByRole('button', { name: 'New Version' }))
    await waitFor(() => expect(newVersionCalls).toBe(1))
    expect(await screen.findByRole('status')).toHaveTextContent('Created new draft version v2')

    // Publish 409 conflict displays backend message
    await user.click(screen.getByRole('button', { name: 'Publish' }))
    await user.click(screen.getByRole('button', { name: 'Confirm Publish' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'this form version is already published',
    )

    // Archive with confirmation
    await user.click(screen.getByRole('button', { name: 'Archive' }))
    await user.click(screen.getByRole('button', { name: 'Confirm Archive' }))
    await waitFor(() => expect(archived).toBe(true))
    expect(await screen.findByRole('status')).toHaveTextContent('Form archived.')
  })
})

const PUBLISHED_MULTI_VERSION_FORM = {
  ...FORM_SUMMARY,
  status: 'published',
  current_version_no: 2,
  current_version_id: 'v2',
  versions: [
    {
      id: 'v2',
      form_id: 'f1',
      version_no: 2,
      immutable: true,
      published_by: 'u1',
      published_at: '2026-12-06T01:00:00Z',
      created_at: '2026-12-06T01:00:00Z',
      schema: {
        sections: [
          {
            key: 'v2_sec',
            title: 'V2 Section',
            fields: [{ key: 'v2_only', label: 'V2 Only Field', type: 'text', required: true }],
          },
        ],
      },
    },
    {
      id: 'v1',
      form_id: 'f1',
      version_no: 1,
      immutable: true,
      published_by: 'u1',
      published_at: '2026-12-06T00:00:00Z',
      created_at: '2026-12-06T00:00:00Z',
      schema: {
        sections: [
          {
            key: 'company',
            title: 'Company',
            fields: [
              { key: 'legal_name', label: 'Legal Name', type: 'text', required: true },
              { key: 'has_iso', label: 'Has ISO', type: 'boolean', required: false },
              {
                key: 'iso_code',
                label: 'ISO Code',
                type: 'select',
                constraints: { options: ['27001', '9001'] },
                visible_when: { field: 'has_iso', op: 'eq', value: true },
                required_when: { field: 'has_iso', op: 'eq', value: true },
              },
              { key: 'soc2_file', label: 'SOC2 File', type: 'file', required: false },
            ],
          },
        ],
      },
    },
  ],
}

describe('Forms submission experience (Substep 16.8b)', () => {
  it('renders version-pinned submission, conditional fields, client+422 validation, and attachment states', async () => {
    let updatedAnswers: Record<string, unknown> | null = null
    let retried = false
    let submitCalls = 0
    const subV1 = {
      id: 's1',
      tenant_id: 't1',
      form_id: 'f1',
      form_version_id: 'v1',
      submitter_id: 'u1',
      vendor_id: null,
      status: 'draft',
      answers: { legal_name: 'Acme', has_iso: false },
      submitted_at: null,
      decided_by: null,
      decided_at: null,
      created_at: '2026-12-06T00:00:00Z',
      updated_at: '2026-12-06T00:00:00Z',
      history: [
        {
          id: 'h1',
          submission_id: 's1',
          from_status: null,
          to_status: 'draft',
          actor_id: 'u1',
          actor_kind: 'human',
          reason: null,
          created_at: '2026-12-06T00:00:00Z',
        },
      ],
    }
    const quarantinedAtt = {
      id: 'a1',
      submission_id: 's1',
      field_key: 'soc2_file',
      filename: 'soc2.pdf',
      content_type: 'application/pdf',
      size_bytes: 120,
      sha256: 'abc',
      status: 'quarantined',
      scan_result: 'scan_unavailable: TimeoutError',
      uploaded_by: 'u1',
      created_at: '2026-12-06T00:00:00Z',
    }
    const rejectedAtt = {
      ...quarantinedAtt,
      id: 'a2',
      filename: 'bad.pdf',
      status: 'rejected',
      scan_result: 'EICAR detected',
    }

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(me(['form.read', 'form.submit'])),
      'GET /api/v1/forms/f1': () => json(PUBLISHED_MULTI_VERSION_FORM),
      'GET /api/v1/form-submissions/s1': () =>
        json(submitCalls > 0 ? { ...subV1, status: 'submitted' } : subV1),
      'GET /api/v1/form-submissions/s1/attachments': () =>
        json({
          items: [
            retried
              ? { ...quarantinedAtt, status: 'released', scan_result: 'clean' }
              : quarantinedAtt,
            rejectedAtt,
          ],
        }),
      'PUT /api/v1/form-submissions/s1/draft': (req) => {
        updatedAnswers = (JSON.parse(String(req?.body)) as { answers: Record<string, unknown> })
          .answers
        return json({ ...subV1, answers: updatedAnswers })
      },
      'POST /api/v1/form-attachments/a1/retry-scan': () => {
        retried = true
        return json({ ...quarantinedAtt, status: 'released', scan_result: 'clean' })
      },
      'POST /api/v1/form-submissions/s1/submit': () => {
        submitCalls += 1
        if (submitCalls === 1) {
          return json({ title: 'Validation failed', detail: 'backend validation failed' }, 422)
        }
        return json({ ...subV1, status: 'submitted' })
      },
    })

    const user = userEvent.setup()
    renderAt('/forms/f1/submit?submissionId=s1')

    // Pinned to v1 (not v2!)
    expect(await screen.findByText(/Published version v1/)).toBeVisible()
    expect(screen.queryByLabelText(/V2 Only Field/)).not.toBeInTheDocument()

    // Conditional field iso_code hidden until has_iso is checked, then required
    expect(screen.queryByLabelText(/ISO Code/)).not.toBeInTheDocument()
    await user.click(screen.getByLabelText(/Has ISO/))
    expect(screen.getByLabelText(/ISO Code/)).toBeVisible()

    // Client-side required validation catches empty conditional field before network call
    await user.click(screen.getByRole('button', { name: 'Submit Form' }))
    expect(await screen.findByText('This field is required.')).toBeVisible()

    // Fill conditional select, save draft, and test attachments (quarantined retry -> released, rejected no download)
    await user.selectOptions(screen.getByLabelText(/ISO Code/), '27001')
    await user.click(screen.getByRole('button', { name: 'Save Draft' }))
    await waitFor(() => expect(updatedAnswers).toMatchObject({ iso_code: '27001', has_iso: true }))

    expect(screen.getByText('quarantined')).toBeVisible()
    expect(screen.getByText('rejected')).toBeVisible()
    expect(screen.queryAllByRole('button', { name: 'Download' })).toHaveLength(0)

    await user.click(screen.getByRole('button', { name: 'Retry Scan' }))
    await waitFor(() => expect(retried).toBe(true))
    expect(await screen.findByRole('button', { name: 'Download' })).toBeVisible()

    // Backend 422 shown on first submit, then succeeds on second submit -> navigates to detail
    await user.click(screen.getByRole('button', { name: 'Submit Form' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('backend validation failed')
    await user.click(screen.getByRole('button', { name: 'Submit Form' }))
    expect(await screen.findByRole('heading', { name: 'Lifecycle History' })).toBeVisible()
  })

  it('renders Submissions Inbox with filters/retry/empty and enforces 4-eyes & review reason on detail', async () => {
    let inboxCalls = 0
    const seenInboxQueries: string[] = []
    let currentSubmitter = 'u1' // first load: same user -> 4-eyes blocked
    let reviewDecisionSent: Record<string, unknown> | null = null

    const submittedSub = {
      id: 's2',
      tenant_id: 't1',
      form_id: 'f1',
      form_version_id: 'v1',
      submitter_id: 'u1',
      vendor_id: null,
      status: 'submitted',
      answers: { legal_name: 'Globex' },
      submitted_at: '2026-12-06T02:00:00Z',
      decided_by: null,
      decided_at: null,
      created_at: '2026-12-06T01:00:00Z',
      updated_at: '2026-12-06T02:00:00Z',
      history: [
        {
          id: 'h1',
          submission_id: 's2',
          from_status: null,
          to_status: 'draft',
          actor_id: 'u1',
          actor_kind: 'human',
          reason: null,
          created_at: '2026-12-06T01:00:00Z',
        },
        {
          id: 'h2',
          submission_id: 's2',
          from_status: 'draft',
          to_status: 'submitted',
          actor_id: 'u1',
          actor_kind: 'human',
          reason: null,
          created_at: '2026-12-06T02:00:00Z',
        },
      ],
    }

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(me(['form.read', 'form.review'])),
      'GET /api/v1/form-submissions': (_req, url) => {
        inboxCalls += 1
        if (url) seenInboxQueries.push(url.search)
        if (inboxCalls === 1) return json({ title: 'Inbox error' }, 503)
        if (url?.searchParams.get('status') === 'rejected') return json({ items: [] })
        return json({ items: [submittedSub] })
      },
      'GET /api/v1/form-submissions/s2': () =>
        json({ ...submittedSub, submitter_id: currentSubmitter }),
      'GET /api/v1/forms/f1': () => json(PUBLISHED_MULTI_VERSION_FORM),
      'GET /api/v1/form-submissions/s2/attachments': () => json({ items: [] }),
      'POST /api/v1/form-submissions/s2/review': (req) => {
        reviewDecisionSent = JSON.parse(String(req?.body)) as Record<string, unknown>
        return json({ ...submittedSub, status: String(reviewDecisionSent.decision) })
      },
    })

    const user = userEvent.setup()
    renderAt('/form-submissions')

    // Error + Retry -> populated inbox
    expect(await screen.findByRole('alert')).toHaveTextContent('Inbox error')
    await user.click(screen.getByRole('button', { name: 'Retry' }))
    expect(await screen.findByText('s2')).toBeVisible()

    // Filter sends status=rejected -> empty state
    await user.selectOptions(screen.getByLabelText('Status'), 'rejected')
    expect(await screen.findByText('No submissions found.')).toBeVisible()
    expect(seenInboxQueries.some((q) => q.includes('status=rejected'))).toBe(true)

    // Reset filter and open submission detail -> 4-eyes blocks self-review
    await user.selectOptions(screen.getByLabelText('Status'), '')
    await user.click(await screen.findByRole('link', { name: 'Open' }))
    expect(await screen.findByText(/Four-eyes policy/)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Accept' })).not.toBeInTheDocument()

    // Switch submitter to another user -> review actions appear, reject requires reason
    currentSubmitter = 'u-other'
    cleanup()
    renderAt('/form-submissions/s2')
    expect(await screen.findByRole('button', { name: 'Accept' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Reject' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/reason is required/i)

    await user.type(screen.getByLabelText(/Reason/), 'Missing signature')
    await user.click(screen.getByRole('button', { name: 'Return for Changes' }))
    await waitFor(() =>
      expect(reviewDecisionSent).toEqual({
        decision: 'returned_for_changes',
        reason: 'Missing signature',
      }),
    )
  })

  it('creates new submission, renders all field types, uploads FormData without Content-Type, downloads released attachment, and maps 422 field errors', async () => {
    let createdNewSub = false
    let uploadFormData: FormData | null = null
    let uploadHeaders: HeadersInit | undefined
    let downloadCalled = false
    const origCreateUrl = URL.createObjectURL
    const origRevokeUrl = URL.revokeObjectURL
    URL.createObjectURL = vi.fn(() => 'blob:mock-url')
    URL.revokeObjectURL = vi.fn()

    try {
      const allTypesForm = {
        ...FORM_SUMMARY,
        id: 'f-all',
        status: 'published',
        current_version_no: 1,
        current_version_id: 'v-all',
        versions: [
          {
            id: 'v-all',
            form_id: 'f-all',
            version_no: 1,
            immutable: true,
            published_by: 'u1',
            published_at: '2026-12-06T00:00:00Z',
            created_at: '2026-12-06T00:00:00Z',
            schema: {
              sections: [
                {
                  key: 'all',
                  title: 'All Types',
                  fields: [
                    { key: 'notes', label: 'Notes', type: 'textarea', required: true },
                    { key: 'headcount', label: 'Headcount', type: 'number', required: true },
                    { key: 'founded_on', label: 'Founded On', type: 'date', required: true },
                    { key: 'contact_email', label: 'Contact Email', type: 'email', required: true },
                    {
                      key: 'regions',
                      label: 'Regions',
                      type: 'multiselect',
                      constraints: { options: ['US', 'EU'] },
                    },
                    { key: 'doc_file', label: 'Doc File', type: 'file', required: false },
                  ],
                },
              ],
            },
          },
        ],
      }

      const newSub = {
        id: 's-new',
        tenant_id: 't1',
        form_id: 'f-all',
        form_version_id: 'v-all',
        submitter_id: 'u1',
        vendor_id: null,
        status: 'draft',
        answers: {},
        submitted_at: null,
        decided_by: null,
        decided_at: null,
        created_at: '2026-12-06T00:00:00Z',
        updated_at: '2026-12-06T00:00:00Z',
        history: [],
      }
      const releasedAtt = {
        id: 'a-rel',
        submission_id: 's-new',
        field_key: 'doc_file',
        filename: 'soc2.pdf',
        content_type: 'application/pdf',
        size_bytes: 9,
        sha256: 'abc',
        status: 'released',
        scan_result: 'clean',
        uploaded_by: 'u1',
        created_at: '2026-12-06T00:00:00Z',
      }

      stubApi({
        '/api/v1/auth/refresh': () => json(SESSION),
        '/api/v1/auth/me': () => json(me(['form.read', 'form.submit'])),
        'GET /api/v1/forms/f-all': () => json(allTypesForm),
        'POST /api/v1/forms/f-all/submissions': () => {
          createdNewSub = true
          return json(newSub, 201)
        },
        'GET /api/v1/form-submissions/s-new': () => json(newSub),
        'POST /api/v1/form-submissions/s-new/attachments': (req) => {
          uploadFormData = req?.body instanceof FormData ? req.body : null
          uploadHeaders = req?.headers
          return json(releasedAtt, 201)
        },
        'GET /api/v1/form-submissions/s-new/attachments': () => json({ items: [releasedAtt] }),
        'GET /api/v1/form-attachments/a-rel/download': () => {
          downloadCalled = true
          return new Response(new Blob(['%PDF-1.4\n']), { status: 200 })
        },
        'POST /api/v1/form-submissions/s-new/submit': () =>
          json(
            {
              title: 'Validation failed',
              detail: 'submission validation failed',
              code: 'VALIDATION_FAILED',
              errors: [{ field: 'notes', message: 'must be at least 10 characters' }],
            },
            422,
          ),
      })

      const user = userEvent.setup()
      renderAt('/forms/f-all/submit')

      expect(await screen.findByLabelText(/Notes/)).toBeVisible()
      expect(screen.getByLabelText(/Headcount/)).toHaveAttribute('type', 'number')
      expect(screen.getByLabelText(/Founded On/)).toHaveAttribute('type', 'date')
      expect(screen.getByLabelText(/Contact Email/)).toHaveAttribute('type', 'email')
      expect(screen.getByLabelText('US')).toHaveAttribute('type', 'checkbox')

      // Upload real File via FormData -> creates submission first, sends FormData without Content-Type
      const file = new File(['%PDF-1.4\n'], 'soc2.pdf', { type: 'application/pdf' })
      await user.upload(screen.getByLabelText(/Doc File/), file)
      await waitFor(() => expect(createdNewSub).toBe(true))
      expect(uploadFormData).not.toBeNull()
      expect(uploadFormData!.get('field_key')).toBe('doc_file')
      expect((uploadFormData!.get('file') as File).name).toBe('soc2.pdf')
      expect(new Headers(uploadHeaders).has('Content-Type')).toBe(false)

      // Download released attachment
      await user.click(await screen.findByRole('button', { name: 'Download' }))
      await waitFor(() => expect(downloadCalled).toBe(true))

      // Fill all fields and trigger backend 422 structured field error
      await user.type(screen.getByLabelText(/Notes/), 'short')
      await user.type(screen.getByLabelText(/Headcount/), '42')
      await user.type(screen.getByLabelText(/Founded On/), '2020-01-15')
      await user.type(screen.getByLabelText(/Contact Email/), 'ops@acme.test')
      await user.click(screen.getByLabelText('US'))
      await user.click(screen.getByRole('button', { name: 'Submit Form' }))

      expect(await screen.findByText('submission validation failed')).toBeVisible()
      expect(await screen.findByText('must be at least 10 characters')).toBeVisible()

      // Editing the affected field clears its field-level error
      await user.type(screen.getByLabelText(/Notes/), ' and longer text')
      expect(screen.queryByText('must be at least 10 characters')).not.toBeInTheDocument()
    } finally {
      URL.createObjectURL = origCreateUrl
      URL.revokeObjectURL = origRevokeUrl
    }
  })

  it('sends Accept/Reject review requests, enforces internal non-owner draft guard, and scopes external vendor detail', async () => {
    const reviewCalls: Record<string, unknown>[] = []
    let mePerms = ['form.read', 'form.review']
    let meRoles = ['compliance_officer']
    let subStatus = 'submitted'
    let subVendorId: string | null = null

    const makeSub = () => ({
      id: 's3',
      tenant_id: 't1',
      form_id: 'f1',
      form_version_id: 'v1',
      submitter_id: 'u-other',
      vendor_id: subVendorId,
      status: subStatus,
      answers: { legal_name: 'Vendor X' },
      submitted_at: '2026-12-06T02:00:00Z',
      decided_by: null,
      decided_at: null,
      created_at: '2026-12-06T01:00:00Z',
      updated_at: '2026-12-06T02:00:00Z',
      history: [],
    })

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(me(mePerms, meRoles)),
      'GET /api/v1/form-submissions/s3': () => json(makeSub()),
      'GET /api/v1/forms/f1': () => json(PUBLISHED_MULTI_VERSION_FORM),
      'GET /api/v1/form-submissions/s3/attachments': () => json({ items: [] }),
      'POST /api/v1/form-submissions/s3/review': (req) => {
        const body = JSON.parse(String(req?.body)) as Record<string, unknown>
        reviewCalls.push(body)
        return json({ ...makeSub(), status: String(body.decision) })
      },
    })

    const user = userEvent.setup()
    renderAt('/form-submissions/s3')
    expect(await screen.findByRole('button', { name: 'Accept' })).toBeVisible()

    // Accept & Reject API calls
    await user.click(screen.getByRole('button', { name: 'Accept' }))
    await waitFor(() => expect(reviewCalls[0]).toEqual({ decision: 'accepted' }))

    await user.type(screen.getByLabelText(/Reason/), 'Invalid tax ID')
    await user.click(screen.getByRole('button', { name: 'Reject' }))
    await waitFor(() =>
      expect(reviewCalls[1]).toEqual({ decision: 'rejected', reason: 'Invalid tax ID' }),
    )

    // Internal employee viewing another user's vendor-linked draft must NOT see Edit & Resubmit
    subStatus = 'draft'
    subVendorId = 'v-ext'
    mePerms = ['form.read', 'form.submit']
    meRoles = ['employee']
    cleanup()
    renderAt('/form-submissions/s3')
    expect(await screen.findByText('Vendor X')).toBeVisible()
    expect(screen.queryByRole('link', { name: 'Edit & Resubmit' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Accept' })).not.toBeInTheDocument()

    // External vendor viewing their vendor-linked draft sees Edit & Resubmit and no review actions
    mePerms = ['form.submit']
    meRoles = ['external_vendor']
    cleanup()
    renderAt('/form-submissions/s3')
    expect(await screen.findByRole('link', { name: 'Edit & Resubmit' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Accept' })).not.toBeInTheDocument()
  })
})
