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
const me = (permissions: string[], roles: string[] = ['tenant_admin']) => ({
  user: { id: 'u1', email: 'reviewer@acme.test', display_name: 'Reviewer', email_verified: true },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles,
  permissions,
  is_platform_admin: false,
})

type FetchMock = (url: string, init?: RequestInit) => Response | Promise<Response>

function stubApi(handlers: Record<string, FetchMock>) {
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === 'string' ? input : input.toString()
    const path = raw.replace(/^https?:\/\/[^/]+/, '')
    if (path === '/api/v1/auth/refresh') return Promise.resolve(json(SESSION))
    const key = Object.keys(handlers).find((k) => path === k || path.startsWith(k + '?'))
    const handler = key ? handlers[key] : undefined
    if (handler) return Promise.resolve(handler(path, init))
    return Promise.resolve(json({ title: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

function renderAt(path: string) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return render(
    <QueryClientProvider client={client}>
      <AuthProvider>
        <RouterProvider router={router} />
      </AuthProvider>
    </QueryClientProvider>,
  )
}

const SAMPLE_USAGE = {
  period_key: '2026-12',
  jobs_reserved: 12,
  tokens_reserved: 28500,
  jobs_limit: 500,
  tokens_limit: 2000000,
}

const SAMPLE_JOBS = [
  {
    id: 'job-queued',
    task_key: 'contract_summary',
    task_version: 1,
    subject_module: 'contracts',
    subject_kind: 'contract',
    subject_id: 'c-1',
    source_document_ids: ['d-1'],
    requested_by: 'u1',
    routing_policy: 'private_only',
    status: 'queued',
    error_code: null,
    created_at: '2026-12-04T09:00:00Z',
    completed_at: null,
  },
  {
    id: 'job-review',
    task_key: 'contract_clause_identification',
    task_version: 1,
    subject_module: 'contracts',
    subject_kind: 'contract',
    subject_id: 'c-2',
    source_document_ids: ['d-2'],
    requested_by: 'u1',
    routing_policy: 'cloud_allowed',
    status: 'needs_review',
    error_code: null,
    created_at: '2026-12-04T08:00:00Z',
    completed_at: '2026-12-04T08:00:05Z',
  },
]

const CLAUSE_RESULT = {
  result_id: 'res-clause',
  job_id: 'job-review',
  task_key: 'contract_clause_identification',
  subject_module: 'contracts',
  subject_kind: 'contract',
  subject_id: 'c-2',
  validation_status: 'valid',
  human_review_status: 'pending',
  apply_status: 'not_applicable',
  apply_supported: true,
  confidence: 0.87,
  confidence_advisory_note:
    'Model confidence is an advisory signal only, not a calibrated probability.',
  summary: null,
  findings: [
    {
      kind: 'identified_clause',
      clause_type: 'indemnity',
      title: 'Mutual Indemnification',
      body: 'Each party indemnifies the other for third-party IP claims.',
      detail: 'Standard mutual indemnity clause.',
      evidence: 'Section 9.1 Mutual Indemnification',
      source_document_id: 'd-2',
      page_no: 4,
    },
    {
      kind: 'identified_clause',
      clause_type: 'termination',
      title: 'Termination for Convenience',
      body: 'Either party may terminate with 30 days written notice.',
      detail: '30-day termination notice.',
      evidence: 'Section 12.2 Termination',
      source_document_id: 'd-2',
      page_no: 7,
    },
  ],
  citations: [
    { source_document_id: 'd-2', page_no: 4, chunk_id: 'ch-4', excerpt: 'Section 9.1...' },
  ],
  provenance: {
    provider_id: 'private-runtime',
    model_id: 'private-default',
    model_version: 'private-v1',
    prompt_template_id: 'tpl-1',
    prompt_template_version: 2,
    prompt_body_hash: 'abc123hash',
    routing_decision: 'tenant_private_only',
    redactions: {},
    source_document_ids: ['d-2'],
  },
  reviews: [],
  created_at: '2026-12-04T08:00:05Z',
  applied_at: null,
  is_stale: false,
  stale_reason: null,
}

beforeEach(() => setAccessToken(null))
afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
})

describe('Trust AI frontend (Step 18.9 Checkpoint 3)', () => {
  it('gates navigation and direct routes by permission and blocks external vendors from review', async () => {
    stubApi({ '/api/v1/auth/me': () => json(me([])) })
    renderAt('/ai-review')
    expect(await screen.findByRole('alert')).toHaveTextContent(/do not have permission/i)
    expect(screen.queryByRole('link', { name: 'Trust AI' })).not.toBeInTheDocument()

    cleanup()
    stubApi({
      '/api/v1/auth/me': () => json(me(['ai.job.read', 'ai.result.review'], ['external_vendor'])),
      '/api/v1/ai/usage': () => json(SAMPLE_USAGE),
      '/api/v1/ai/jobs': () => json({ items: [] }),
    })
    renderAt('/ai-review/queue')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /do not have permission to access the internal AI Review Queue/i,
    )
    expect(screen.queryByRole('link', { name: 'Review Queue' })).not.toBeInTheDocument()
  })

  it('renders Overview quota, filters jobs, refreshes, and cancels queued jobs', async () => {
    const user = userEvent.setup()
    let jobs = [...SAMPLE_JOBS]
    const fetchMock = stubApi({
      '/api/v1/auth/me': () => json(me(['ai.job.read', 'ai.job.create', 'ai.result.review'])),
      '/api/v1/ai/usage': () => json(SAMPLE_USAGE),
      '/api/v1/ai/jobs': (url) => {
        const u = new URL(`http://test${url}`)
        const st = u.searchParams.get('status')
        return json({ items: st ? jobs.filter((j) => j.status === st) : jobs })
      },
      '/api/v1/ai/jobs/job-queued/cancel': () => {
        jobs = jobs.map((j) => (j.id === 'job-queued' ? { ...j, status: 'cancelled' } : j))
        return json({ ...SAMPLE_JOBS[0], status: 'cancelled' })
      },
    })

    renderAt('/ai-review')
    expect(await screen.findByText('12 / 500')).toBeVisible()
    expect(screen.getByText(/Advisory-only notice:/i)).toBeVisible()
    expect(screen.getByText('Contract Summary')).toBeVisible()
    expect(screen.getByText('Contract Clause Identification')).toBeVisible()

    // Only queued job has Cancel button
    const cancelButtons = screen.getAllByRole('button', { name: 'Cancel' })
    expect(cancelButtons).toHaveLength(1)
    await user.click(cancelButtons[0]!)
    expect(await screen.findByRole('status')).toHaveTextContent(/cancelled/i)

    // Filter by status
    await user.selectOptions(screen.getByLabelText('Status'), 'needs_review')
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('/api/v1/ai/jobs?status=needs_review'),
        expect.anything(),
      )
    })

    await user.click(screen.getByRole('button', { name: 'Refresh' }))
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('/api/v1/ai/usage'),
        expect.anything(),
      )
    })
  })

  it('filters and paginates the Review Queue with empty and error states', async () => {
    const user = userEvent.setup()
    let failNext = false
    const items = Array.from({ length: 25 }, (_, i) => ({
      result_id: `res-${i + 1}`,
      job_id: `job-${i + 1}`,
      task_key: 'contract_summary',
      subject_module: 'contracts',
      subject_kind: 'contract',
      subject_id: `c-${i + 1}`,
      validation_status: 'valid',
      human_review_status: 'pending',
      apply_status: 'not_applicable',
      apply_supported: false,
      confidence: 0.82,
      finding_count: 1,
      citation_count: 1,
      source_document_ids: ['d-1'],
      created_at: '2026-12-04T08:00:00Z',
      applied_at: null,
    }))

    const fetchMock = stubApi({
      '/api/v1/auth/me': () => json(me(['ai.result.review'])),
      '/api/v1/ai/review-queue': (url) => {
        if (failNext) return json({ title: 'Server error' }, 500)
        const u = new URL(`http://test${url}`)
        const mod = u.searchParams.get('subject_module')
        const offset = Number(u.searchParams.get('offset') ?? '0')
        if (mod === 'forms') {
          return json({
            items: [],
            total: 0,
            limit: 25,
            offset: 0,
            summary: { by_module: {}, by_review_status: {} },
          })
        }
        return json({
          items: offset === 0 ? items : [items[0]],
          total: 26,
          limit: 25,
          offset,
          summary: { by_module: { contracts: 26 }, by_review_status: { pending: 26 } },
        })
      },
    })

    renderAt('/ai-review/queue')
    expect(await screen.findByText('Total matching: 26')).toBeVisible()
    expect(screen.getByText('Showing 1–25 of 26')).toBeVisible()

    // Paginate forward
    await user.click(screen.getByRole('button', { name: 'Next' }))
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining('offset=25'),
        expect.anything(),
      )
    })

    // Filter to empty state
    await user.selectOptions(screen.getByLabelText('Module'), 'forms')
    expect(
      await screen.findByText(/No valid AI results require review for the selected filters/i),
    ).toBeVisible()

    // Error state
    failNext = true
    await user.selectOptions(screen.getByLabelText('Module'), 'vendors')
    expect(await screen.findByRole('alert')).toHaveTextContent('Server error')
  })

  it('blocks review/apply on stale results and renders invalid results read-only', async () => {
    stubApi({
      '/api/v1/auth/me': () => json(me(['ai.result.review'])),
      '/api/v1/ai/results/res-stale': () =>
        json({
          ...CLAUSE_RESULT,
          result_id: 'res-stale',
          is_stale: true,
          stale_reason: 'contract body changed since analysis',
        }),
      '/api/v1/ai/results/res-invalid': () =>
        json({
          ...CLAUSE_RESULT,
          result_id: 'res-invalid',
          validation_status: 'invalid',
          human_review_status: 'not_required',
        }),
    })

    renderAt('/ai-review/results/res-stale')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /contract body changed since analysis.*Review and apply actions are disabled/i,
    )
    expect(screen.getByText('Mutual Indemnification')).toBeVisible()
    expect(screen.getByText('abc123hash')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Submit review' })).not.toBeInTheDocument()

    cleanup()
    renderAt('/ai-review/results/res-invalid')
    expect(await screen.findByText(/Read-only diagnostic view:/i)).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Submit review' })).not.toBeInTheDocument()
  })

  it('handles task-specific reviews, finding selection, apply gating, duplicate-submit, and 409 conflict', async () => {
    const user = userEvent.setup()
    let postedBodies: Record<string, unknown>[] = []
    let resolvePending: ((r: Response) => void) | null = null
    let conflictMode = false

    stubApi({
      '/api/v1/auth/me': () => json(me(['ai.result.review'])),
      '/api/v1/ai/results/res-clause': () => json(CLAUSE_RESULT),
      '/api/v1/ai/results/res-clause/review': (_, init) => {
        postedBodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>)
        if (conflictMode) {
          return json({ title: 'Conflict', detail: 'ai result already reviewed' }, 409)
        }
        return new Promise<Response>((resolve) => {
          resolvePending = resolve
        })
      },
      '/api/v1/ai/results/res-advisory': () =>
        json({
          ...CLAUSE_RESULT,
          result_id: 'res-advisory',
          task_key: 'contract_summary',
          apply_supported: false,
          summary: 'Original contract summary',
          findings: [],
        }),
      '/api/v1/ai/results/res-advisory/review': (_, init) => {
        postedBodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>)
        return json({
          result_id: 'res-advisory',
          job_id: 'job-1',
          human_review_status: 'edited',
          apply_status: 'not_applicable',
        })
      },
      '/api/v1/ai/results/res-vendor': () =>
        json({
          ...CLAUSE_RESULT,
          result_id: 'res-vendor',
          task_key: 'vendor_document_extraction',
          subject_module: 'vendors',
          subject_kind: 'vendor',
          apply_supported: true,
          findings: [
            {
              kind: 'expiry_date',
              requirement_key: 'soc2_report',
              expires_on: '2027-01-15',
              evidence: 'Valid through 2027-01-15',
            },
          ],
        }),
      '/api/v1/ai/results/res-vendor/review': (_, init) => {
        postedBodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>)
        return json({
          result_id: 'res-vendor',
          job_id: 'job-2',
          human_review_status: 'edited',
          apply_status: 'applied',
        })
      },
    })

    // 1. Multi-finding contract_clause_identification accept + apply + duplicate-submit guard
    renderAt('/ai-review/results/res-clause')
    await screen.findByText('Mutual Indemnification')
    await user.selectOptions(screen.getByLabelText('Selected Clause Finding'), '1')
    await user.click(screen.getByLabelText(/Apply accepted output to owning record/i))
    const submitBtn = screen.getByRole('button', { name: 'Submit review' })
    await user.click(submitBtn)
    expect(submitBtn).toBeDisabled()
    expect(postedBodies[0]).toMatchObject({
      decision: 'accepted',
      apply_to_record: true,
      finding_index: 1,
    })
    resolvePending!(
      json({
        result_id: 'res-clause',
        job_id: 'job-review',
        human_review_status: 'accepted',
        apply_status: 'applied',
        selected_finding_index: 1,
      }),
    )
    expect(await screen.findByRole('status')).toHaveTextContent(
      /Review recorded \(accepted\)\. Apply status: applied\./,
    )

    // 2. 409 Conflict refreshes result + queue and displays conflict message
    cleanup()
    conflictMode = true
    const fetchMock = stubApi({
      '/api/v1/auth/me': () => json(me(['ai.result.review'])),
      '/api/v1/ai/results/res-clause': () => json(CLAUSE_RESULT),
      '/api/v1/ai/results/res-clause/review': () =>
        json({ title: 'Conflict', detail: 'ai result already reviewed' }, 409),
    })
    renderAt('/ai-review/results/res-clause')
    await user.click(await screen.findByRole('button', { name: 'Submit review' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /may have changed or been reviewed concurrently\. Its latest state is being refreshed\./i,
    )
    await waitFor(() => {
      const resultGets = fetchMock.mock.calls.filter(([u]) =>
        String(u).endsWith('/api/v1/ai/results/res-clause'),
      )
      expect(resultGets.length).toBeGreaterThanOrEqual(2)
    })

    // 3. Advisory-only task cannot apply and submits { summary }
    cleanup()
    postedBodies = []
    stubApi({
      '/api/v1/auth/me': () => json(me(['ai.result.review'])),
      '/api/v1/ai/results/res-advisory': () =>
        json({
          ...CLAUSE_RESULT,
          result_id: 'res-advisory',
          task_key: 'contract_summary',
          apply_supported: false,
          summary: 'Original contract summary',
          findings: [],
        }),
      '/api/v1/ai/results/res-advisory/review': (_, init) => {
        postedBodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>)
        return json({
          result_id: 'res-advisory',
          job_id: 'job-1',
          human_review_status: 'edited',
          apply_status: 'not_applicable',
        })
      },
    })
    renderAt('/ai-review/results/res-advisory')
    await screen.findByText('Original contract summary')
    expect(
      screen.queryByLabelText(/Apply accepted output to owning record/i),
    ).not.toBeInTheDocument()
    await user.selectOptions(screen.getByLabelText('Decision'), 'edited')
    const sumInput = screen.getByLabelText('Edited Summary')
    await user.clear(sumInput)
    await user.type(sumInput, 'Corrected summary')
    await user.click(screen.getByRole('button', { name: 'Submit review' }))
    expect(await screen.findByRole('status')).toHaveTextContent(/edited/)
    expect(postedBodies[0]).toMatchObject({
      decision: 'edited',
      edited_output: { summary: 'Corrected summary' },
      apply_to_record: false,
    })

    // 4. vendor_document_extraction edited output uses requirement_key & expires_on
    cleanup()
    postedBodies = []
    stubApi({
      '/api/v1/auth/me': () => json(me(['ai.result.review'])),
      '/api/v1/ai/results/res-vendor': () =>
        json({
          ...CLAUSE_RESULT,
          result_id: 'res-vendor',
          task_key: 'vendor_document_extraction',
          subject_module: 'vendors',
          subject_kind: 'vendor',
          apply_supported: true,
          findings: [
            {
              kind: 'expiry_date',
              requirement_key: 'soc2_report',
              expires_on: '2027-01-15',
              evidence: 'Valid through 2027-01-15',
            },
          ],
        }),
      '/api/v1/ai/results/res-vendor/review': (_, init) => {
        postedBodies.push(JSON.parse(String(init?.body)) as Record<string, unknown>)
        return json({
          result_id: 'res-vendor',
          job_id: 'job-2',
          human_review_status: 'edited',
          apply_status: 'applied',
        })
      },
    })
    renderAt('/ai-review/results/res-vendor')
    await user.selectOptions(await screen.findByLabelText('Decision'), 'edited')
    const expInput = screen.getByLabelText('Expiry Date (YYYY-MM-DD)')
    await user.clear(expInput)
    await user.type(expInput, '2027-06-30')
    await user.click(screen.getByLabelText(/Apply accepted output to owning record/i))
    await user.click(screen.getByRole('button', { name: 'Submit review' }))
    expect(await screen.findByRole('status')).toHaveTextContent(/applied/)
    expect(postedBodies[0]).toMatchObject({
      decision: 'edited',
      edited_output: { requirement_key: 'soc2_report', expires_on: '2027-06-30' },
      apply_to_record: true,
    })
  })

  it('restricts AI Settings to tenant.admin and updates routing policy safely', async () => {
    const user = userEvent.setup()
    stubApi({
      '/api/v1/auth/me': () => json(me(['ai.job.read', 'ai.result.review'])),
    })
    renderAt('/ai-review/settings')
    expect(await screen.findByRole('alert')).toHaveTextContent(/tenant\.admin/)
    expect(screen.queryByRole('link', { name: 'AI Settings' })).not.toBeInTheDocument()

    cleanup()
    let policy = 'private_only'
    stubApi({
      '/api/v1/auth/me': () => json(me(['ai.job.read', 'ai.result.review', 'tenant.admin'])),
      '/api/v1/tenants/current': () =>
        json({
          id: 't1',
          name: 'Acme',
          slug: 'acme',
          status: 'active',
          vendor_four_eyes: false,
          contract_four_eyes: false,
          contract_approval_threshold: 0,
          ai_routing_policy: policy,
        }),
      '/api/v1/tenants/current/settings': (_, init) => {
        const body = JSON.parse(String(init?.body)) as { ai_routing_policy: string }
        policy = body.ai_routing_policy
        return json({
          id: 't1',
          name: 'Acme',
          slug: 'acme',
          status: 'active',
          vendor_four_eyes: false,
          contract_four_eyes: false,
          contract_approval_threshold: 0,
          ai_routing_policy: policy,
        })
      },
    })

    renderAt('/ai-review/settings')
    expect(await screen.findByTestId('current-routing-policy')).toHaveTextContent('private_only')
    await user.click(screen.getByRole('radio', { name: /cloud_allowed/i }))
    await user.click(screen.getByRole('button', { name: 'Save routing policy' }))
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Tenant AI routing policy updated to "cloud_allowed".',
    )
    expect(screen.getByTestId('current-routing-policy')).toHaveTextContent('cloud_allowed')
  })
})
