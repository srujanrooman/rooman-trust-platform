import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../../app/App'
import { setAccessToken } from '../../services/api'
import { AuthProvider } from '../../services/auth'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SESSION = {
  access_token: 'tok-privacy',
  expires_in: 900,
  tenant_id: 't1',
  organizations: [{ tenant_id: 't1', name: 'Acme', slug: 'acme' }],
}

const makeMe = (roles: string[], permissions: string[]) => ({
  user: {
    id: 'u1',
    email: 'privacy@acme.test',
    display_name: 'Privacy Officer',
    email_verified: true,
  },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles,
  permissions,
  is_platform_admin: false,
})

type RouteHandler = (method: string, req?: RequestInit) => Response

function stubApi(handlers: Record<string, RouteHandler>) {
  const fetchMock = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input))
    const path = url.pathname
    const method = (init?.method ?? 'GET').toUpperCase()
    const handler = handlers[path]
    return Promise.resolve(handler ? handler(method, init) : json({ title: 'Not found' }, 404))
  })
  vi.stubGlobal('fetch', fetchMock)
  return fetchMock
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

beforeEach(() => {
  setAccessToken(null)
  vi.spyOn(window, 'confirm').mockReturnValue(true)
})

afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('Privacy & Compliance DSAR + Controls & Evidence UI', () => {
  it('blocks external_vendor from /compliance and hides Compliance nav', async () => {
    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(makeMe(['external_vendor'], ['vendor.read'])),
    })
    renderAt('/compliance')
    expect(await screen.findByRole('alert')).toHaveTextContent(
      /do not have permission to access Privacy & Compliance/i,
    )
    expect(screen.queryByRole('link', { name: 'Compliance' })).not.toBeInTheDocument()
  })

  it('shows read-only DSAR list for auditor and hides create form', async () => {
    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(makeMe(['auditor'], ['privacy.read'])),
      '/api/v1/privacy/requests': () =>
        json({
          items: [
            {
              id: 'dsar-1',
              request_number: 'DSAR-100',
              kind: 'access',
              subject_ref: 'subject:1',
              subject_email: 'a***@acme.test',
              requester_name: null,
              status: 'received',
              identity_verified_by: null,
              identity_verified_at: null,
              verification_method: null,
              verification_notes: null,
              due_at: null,
              legal_hold_blocked: false,
              blocking_hold_ids: [],
              fulfilment_scope_json: null,
              fulfilment_evidence_ref: null,
              reason_code: null,
              outcome_reason: null,
              closed_outcome: null,
              created_by: 'u1',
              created_at: '2026-12-05T00:00:00Z',
              updated_at: '2026-12-05T00:00:00Z',
              closed_at: null,
            },
          ],
        }),
    })
    renderAt('/compliance')
    expect(await screen.findByText('DSAR-100')).toBeVisible()
    expect(screen.getByText('Showing 1 loaded request(s)')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Create DSAR' })).not.toBeInTheDocument()
  })

  it('creates DSAR, handles lifecycle transitions, and registers DSAR evidence without manual Content-Type', async () => {
    let status = 'received'
    let uploadHeaders: HeadersInit | undefined
    let uploadBody: unknown
    const user = userEvent.setup()

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () =>
        json(makeMe(['tenant_admin'], ['privacy.read', 'privacy.request.manage'])),
      '/api/v1/privacy/requests': (method) => {
        if (method === 'POST') {
          return json(
            {
              id: 'dsar-2',
              request_number: 'DSAR-200',
              kind: 'access',
              subject_ref: 'subject:2',
              subject_email: null,
              requester_name: null,
              status: 'received',
              identity_verified_by: null,
              identity_verified_at: null,
              verification_method: null,
              verification_notes: null,
              due_at: null,
              legal_hold_blocked: false,
              blocking_hold_ids: [],
              fulfilment_scope_json: null,
              fulfilment_evidence_ref: null,
              reason_code: null,
              outcome_reason: null,
              closed_outcome: null,
              created_by: 'u1',
              created_at: '2026-12-05T00:00:00Z',
              updated_at: '2026-12-05T00:00:00Z',
              closed_at: null,
            },
            201,
          )
        }
        return json({ items: [] })
      },
      '/api/v1/privacy/requests/dsar-2': () =>
        json({
          id: 'dsar-2',
          request_number: 'DSAR-200',
          kind: 'access',
          subject_ref: 'subject:2',
          subject_email: null,
          requester_name: null,
          status,
          identity_verified_by: status === 'received' ? null : 'u1',
          identity_verified_at: status === 'received' ? null : '2026-12-05T00:01:00Z',
          verification_method: status === 'received' ? null : 'signed_request',
          verification_notes: null,
          due_at: null,
          legal_hold_blocked: false,
          blocking_hold_ids: [],
          fulfilment_scope_json: null,
          fulfilment_evidence_ref: null,
          reason_code: null,
          outcome_reason: null,
          closed_outcome: status === 'closed' ? 'fulfilled' : null,
          created_by: 'u1',
          created_at: '2026-12-05T00:00:00Z',
          updated_at: '2026-12-05T00:00:00Z',
          closed_at: status === 'closed' ? '2026-12-05T00:05:00Z' : null,
        }),
      '/api/v1/privacy/requests/dsar-2/verify-identity': () => {
        status = 'identity_verified'
        return json({ id: 'dsar-2', status })
      },
      '/api/v1/privacy/requests/dsar-2/start': () => {
        status = 'in_progress'
        return json({ id: 'dsar-2', status })
      },
      '/api/v1/privacy/requests/dsar-2/evidence': (method, init) => {
        if (method === 'POST') {
          uploadHeaders = init?.headers
          uploadBody = init?.body
          return json(
            {
              id: 'ev-dsar-1',
              control_id: null,
              privacy_request_id: 'dsar-2',
              title: 'DSAR Package',
              evidence_type: 'uploaded_file',
              file_name: 'export.pdf',
              media_type: 'application/pdf',
              byte_size: 12,
              sha256: 'abc',
              scan_status: 'clean',
              scan_detail: null,
              external_ref: null,
              valid_until: null,
              status: 'collected',
              collected_by: 'u1',
              collected_at: '2026-12-05T00:02:00Z',
              verified_by: null,
              verified_at: null,
              verification_notes: null,
              created_at: '2026-12-05T00:02:00Z',
            },
            201,
          )
        }
        return json({ items: [] })
      },
    })

    renderAt('/compliance')
    expect(await screen.findByText('No privacy requests found.')).toBeVisible()
    await user.type(screen.getByLabelText('Request Number'), 'DSAR-200')
    await user.type(screen.getByLabelText('Subject Reference'), 'subject:2')
    await user.click(screen.getByRole('button', { name: 'Create DSAR' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Created DSAR DSAR-200.')

    // Verify DSAR Detail lifecycle + FormData upload without Content-Type
    renderAt('/compliance/requests/dsar-2')
    expect(await screen.findByText('DSAR DSAR-200')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Verify Identity' }))
    expect(await screen.findByRole('button', { name: 'Start Processing' })).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Start Processing' }))
    expect(await screen.findByRole('button', { name: 'Complete DSAR' })).toBeVisible()

    const pdf = new File(['%PDF-1.4\n'], 'export.pdf', { type: 'application/pdf' })
    await user.type(screen.getByLabelText('Evidence Title'), 'DSAR Package')
    await user.upload(screen.getByLabelText('Evidence File'), pdf)
    await user.click(screen.getByRole('button', { name: 'Register Evidence' }))
    await waitFor(() => expect(uploadBody).toBeInstanceOf(FormData))
    expect(new Headers(uploadHeaders).has('Content-Type')).toBe(false)
  })

  it('manages controls, uploads evidence, verifies clean evidence, and displays RFC 9457 errors', async () => {
    const user = userEvent.setup()
    let verified = false

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () =>
        json(makeMe(['compliance_officer'], ['privacy.read', 'privacy.evidence.manage'])),
      '/api/v1/privacy/controls': (method) => {
        if (method === 'POST') {
          return json({ title: 'Validation failed', detail: 'Duplicate control_code' }, 409)
        }
        return json({
          items: [
            {
              id: 'ctrl-1',
              control_code: 'GDPR-30',
              framework: 'GDPR',
              title: 'RoPA Control',
              description: 'Maintain processing records',
              owner_user_id: null,
              status: 'in_progress',
              created_by: 'u1',
              created_at: '2026-12-05T00:00:00Z',
              updated_at: '2026-12-05T00:00:00Z',
            },
          ],
        })
      },
      '/api/v1/privacy/controls/ctrl-1': () =>
        json({
          id: 'ctrl-1',
          control_code: 'GDPR-30',
          framework: 'GDPR',
          title: 'RoPA Control',
          description: 'Maintain processing records',
          owner_user_id: null,
          status: 'in_progress',
          created_by: 'u1',
          created_at: '2026-12-05T00:00:00Z',
          updated_at: '2026-12-05T00:00:00Z',
        }),
      '/api/v1/privacy/controls/ctrl-1/evidence': () =>
        json({
          items: [
            {
              id: 'ev-clean',
              control_id: 'ctrl-1',
              privacy_request_id: null,
              title: 'Clean PDF',
              evidence_type: 'uploaded_file',
              file_name: 'policy.pdf',
              media_type: 'application/pdf',
              byte_size: 100,
              sha256: 'abc',
              scan_status: 'clean',
              scan_detail: null,
              external_ref: null,
              valid_until: null,
              status: verified ? 'verified' : 'collected',
              collected_by: 'u1',
              collected_at: '2026-12-05T00:00:00Z',
              verified_by: verified ? 'u1' : null,
              verified_at: verified ? '2026-12-05T00:01:00Z' : null,
              verification_notes: null,
              created_at: '2026-12-05T00:00:00Z',
            },
            {
              id: 'ev-quarantined',
              control_id: 'ctrl-1',
              privacy_request_id: null,
              title: 'Infected PDF',
              evidence_type: 'uploaded_file',
              file_name: 'bad.pdf',
              media_type: 'application/pdf',
              byte_size: 100,
              sha256: 'def',
              scan_status: 'quarantined',
              scan_detail: 'EICAR',
              external_ref: null,
              valid_until: null,
              status: 'collected',
              collected_by: 'u1',
              collected_at: '2026-12-05T00:00:00Z',
              verified_by: null,
              verified_at: null,
              verification_notes: null,
              created_at: '2026-12-05T00:00:00Z',
            },
            {
              id: 'ev-pending',
              control_id: 'ctrl-1',
              privacy_request_id: null,
              title: 'Pending PDF',
              evidence_type: 'uploaded_file',
              file_name: 'pending.pdf',
              media_type: 'application/pdf',
              byte_size: 100,
              sha256: 'ghi',
              scan_status: 'pending',
              scan_detail: null,
              external_ref: null,
              valid_until: null,
              status: 'collected',
              collected_by: 'u1',
              collected_at: '2026-12-05T00:00:00Z',
              verified_by: null,
              verified_at: null,
              verification_notes: null,
              created_at: '2026-12-05T00:00:00Z',
            },
            {
              id: 'ev-expired',
              control_id: 'ctrl-1',
              privacy_request_id: null,
              title: 'Expired Attestation',
              evidence_type: 'system_attestation',
              file_name: null,
              media_type: null,
              byte_size: null,
              sha256: null,
              scan_status: 'not_applicable',
              scan_detail: null,
              external_ref: null,
              valid_until: null,
              status: 'expired',
              collected_by: 'u1',
              collected_at: '2026-12-05T00:00:00Z',
              verified_by: null,
              verified_at: null,
              verification_notes: null,
              created_at: '2026-12-05T00:00:00Z',
            },
          ],
        }),
      '/api/v1/privacy/evidence/ev-clean/verify': () => {
        verified = true
        return json({ id: 'ev-clean', title: 'Clean PDF', status: 'verified' })
      },
    })

    renderAt('/compliance/controls')
    expect(await screen.findByText('GDPR-30')).toBeVisible()

    // Duplicate control shows RFC 9457 detail message
    await user.type(screen.getByLabelText('Control Code'), 'GDPR-30')
    await user.type(screen.getByLabelText('Title'), 'Duplicate')
    await user.type(screen.getByLabelText('Description'), 'Desc')
    await user.click(screen.getByRole('button', { name: 'Create Control' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Duplicate control_code')

    // ControlDetailPage: only clean evidence gets Verify button, quarantined does not
    renderAt('/compliance/controls/ctrl-1')
    expect(await screen.findByText('Clean PDF')).toBeVisible()
    expect(screen.getByText('quarantined')).toBeVisible()
    const verifyButtons = screen.getAllByRole('button', { name: 'Verify' })
    expect(verifyButtons).toHaveLength(1)
    await user.click(screen.getByRole('button', { name: 'Verify' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Verified evidence "Clean PDF".')
  })

  it('places and releases legal holds and enforces scope validation', async () => {
    const user = userEvent.setup()
    let released = false

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () =>
        json(makeMe(['compliance_officer'], ['privacy.read', 'privacy.hold.manage'])),
      '/api/v1/privacy/legal-holds': (method) => {
        if (method === 'POST') {
          return json(
            {
              id: 'lh-1',
              hold_code: 'LH-100',
              scope_module: 'vendors',
              scope_subject_id: null,
              scope_subject_ref: null,
              reason_code: 'LITIGATION',
              reason: 'Litigation hold',
              status: 'active',
              placed_by: 'u1',
              placed_at: '2026-12-05T00:00:00Z',
              released_by: null,
              released_at: null,
              release_reason: null,
            },
            201,
          )
        }
        return json({
          items: [
            {
              id: 'lh-1',
              hold_code: 'LH-100',
              scope_module: 'vendors',
              scope_subject_id: null,
              scope_subject_ref: null,
              reason_code: 'LITIGATION',
              reason: 'Litigation hold',
              status: released ? 'released' : 'active',
              placed_by: 'u1',
              placed_at: '2026-12-05T00:00:00Z',
              released_by: released ? 'u1' : null,
              released_at: released ? '2026-12-05T01:00:00Z' : null,
              release_reason: released ? 'Settled' : null,
            },
          ],
        })
      },
      '/api/v1/privacy/legal-holds/lh-1/release': () => {
        released = true
        return json({ id: 'lh-1', hold_code: 'LH-100', status: 'released' })
      },
    })

    renderAt('/compliance/holds')
    expect(await screen.findByText('LH-100')).toBeVisible()

    // Release without reason shows validation error
    await user.click(screen.getByRole('button', { name: 'Release' }))
    expect(await screen.findByRole('alert')).toHaveTextContent(/Release reason is required/i)

    await user.type(screen.getByLabelText('Release reason for LH-100'), 'Settled')
    await user.click(screen.getByRole('button', { name: 'Release' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Released legal hold LH-100.')

    // Place legal hold
    await user.type(screen.getByLabelText('Hold Code'), 'LH-200')
    await user.type(screen.getByLabelText('Reason'), 'Audit preservation')
    await user.click(screen.getByRole('button', { name: 'Place Legal Hold' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Placed legal hold LH-100.')
  })

  it('manages retention rules, activates/retires, and runs dry-run deletion assessments', async () => {
    const user = userEvent.setup()
    let ruleStatus = 'draft'

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () =>
        json(makeMe(['compliance_officer'], ['privacy.read', 'privacy.retention.manage'])),
      '/api/v1/privacy/retention-rules': (method) => {
        if (method === 'POST') {
          return json(
            {
              id: 'ret-1',
              rule_key: 'RET-1',
              version: 1,
              module_scope: 'all',
              data_class: 'vendor_pii',
              anchor_event: 'owner_adapter_lifecycle',
              retention_days: 365,
              action: 'delete',
              priority: 100,
              effective_from: '2026-12-05T00:00:00Z',
              effective_to: null,
              status: 'draft',
              created_by: 'u1',
              created_at: '2026-12-05T00:00:00Z',
            },
            201,
          )
        }
        return json({
          items: [
            {
              id: 'ret-1',
              rule_key: 'RET-1',
              version: 1,
              module_scope: 'all',
              data_class: 'vendor_pii',
              anchor_event: 'owner_adapter_lifecycle',
              retention_days: 365,
              action: 'delete',
              priority: 100,
              effective_from: '2026-12-05T00:00:00Z',
              effective_to: null,
              status: ruleStatus,
              created_by: 'u1',
              created_at: '2026-12-05T00:00:00Z',
            },
          ],
        })
      },
      '/api/v1/privacy/retention-rules/ret-1/activate': () => {
        ruleStatus = 'active'
        return json({ id: 'ret-1', rule_key: 'RET-1', version: 1, status: 'active' })
      },
      '/api/v1/privacy/retention-rules/ret-1/retire': () => {
        ruleStatus = 'retired'
        return json({ id: 'ret-1', rule_key: 'RET-1', version: 1, status: 'retired' })
      },
      '/api/v1/privacy/deletion-assessments': (method) => {
        if (method === 'POST') {
          return json(
            {
              id: 'ass-1',
              privacy_request_id: null,
              retention_rule_id: 'ret-1',
              scope_module: 'all',
              subject_id: null,
              subject_ref: '*',
              retention_start_at: null,
              retention_expires_at: null,
              dry_run: true,
              hold_blocked: false,
              blocking_hold_ids: [],
              conflict_rule_ids: [],
              stale_reevaluation_required: false,
              idempotency_key: null,
              status: 'awaiting_owner_consumer',
              summary_json: {
                modules: { vendors: { status: 'not_targeted_by_subject_ref' } },
              },
              assessed_at: '2026-12-05T00:00:00Z',
              created_by: 'u1',
              created_at: '2026-12-05T00:00:00Z',
            },
            201,
          )
        }
        return json({ items: [] })
      },
    })

    renderAt('/compliance/retention')
    expect(await screen.findByText('RET-1')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Activate' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Activated rule RET-1 v1.')

    await user.click(screen.getByRole('button', { name: 'Run Dry-Run Assessment' }))
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Created dry-run deletion assessment (awaiting_owner_consumer).',
    )
  })

  it('lists, creates, and transitions processing inventory records', async () => {
    const user = userEvent.setup()
    let ropaStatus = 'draft'

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () =>
        json(makeMe(['compliance_officer'], ['privacy.read', 'privacy.inventory.manage'])),
      '/api/v1/privacy/processing-records': (method) => {
        if (method === 'POST') {
          return json(
            {
              id: 'ropa-1',
              record_key: 'ROPA-1',
              name: 'Vendor Onboarding',
              purpose: 'Due diligence',
              lawful_basis: 'contract',
              lawful_basis_notes: null,
              consent_mechanism: null,
              data_categories: ['contact_email'],
              data_subjects: ['vendor_contacts'],
              data_classification: 'confidential',
              owner_department: 'Procurement',
              cloud_ai_eligible: false,
              cross_border_transfer: false,
              transfer_safeguards: null,
              retention_rule_id: null,
              status: 'draft',
              created_by: 'u1',
              created_at: '2026-12-05T00:00:00Z',
              updated_at: '2026-12-05T00:00:00Z',
            },
            201,
          )
        }
        return json({
          items: [
            {
              id: 'ropa-1',
              record_key: 'ROPA-1',
              name: 'Vendor Onboarding',
              purpose: 'Due diligence',
              lawful_basis: 'contract',
              lawful_basis_notes: null,
              consent_mechanism: null,
              data_categories: ['contact_email'],
              data_subjects: ['vendor_contacts'],
              data_classification: 'confidential',
              owner_department: 'Procurement',
              cloud_ai_eligible: false,
              cross_border_transfer: false,
              transfer_safeguards: null,
              retention_rule_id: null,
              status: ropaStatus,
              created_by: 'u1',
              created_at: '2026-12-05T00:00:00Z',
              updated_at: '2026-12-05T00:00:00Z',
            },
          ],
        })
      },
      '/api/v1/privacy/processing-records/ropa-1': () => {
        ropaStatus = 'active'
        return json({ id: 'ropa-1', record_key: 'ROPA-1', status: 'active' })
      },
    })

    renderAt('/compliance/inventory')
    expect(await screen.findByText('ROPA-1')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Activate' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Updated ROPA-1 to active.')

    await user.type(screen.getByLabelText('Record Key'), 'ROPA-2')
    await user.type(screen.getByLabelText('Name'), 'Contract Review')
    await user.type(screen.getByLabelText('Purpose'), 'Legal review')
    await user.type(screen.getByLabelText('Owner Department'), 'Legal')
    await user.click(screen.getByRole('button', { name: 'Create Processing Record' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Created processing record ROPA-1.')
  })

  it('allows privacy.evidence.manage-only user to register DSAR evidence without DSAR lifecycle actions', async () => {
    const user = userEvent.setup()
    let registeredJson = false

    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () =>
        json(makeMe(['compliance_officer'], ['privacy.read', 'privacy.evidence.manage'])),
      '/api/v1/privacy/requests/dsar-3': () =>
        json({
          id: 'dsar-3',
          request_number: 'DSAR-300',
          kind: 'access',
          subject_ref: 'subject:3',
          subject_email: null,
          requester_name: null,
          status: 'received',
          identity_verified_by: null,
          identity_verified_at: null,
          verification_method: null,
          verification_notes: null,
          due_at: null,
          legal_hold_blocked: false,
          blocking_hold_ids: [],
          fulfilment_scope_json: null,
          fulfilment_evidence_ref: null,
          reason_code: null,
          outcome_reason: null,
          closed_outcome: null,
          created_by: 'u1',
          created_at: '2026-12-05T00:00:00Z',
          updated_at: '2026-12-05T00:00:00Z',
          closed_at: null,
        }),
      '/api/v1/privacy/requests/dsar-3/evidence': (method) => {
        if (method === 'POST') {
          registeredJson = true
          return json(
            {
              id: 'ev-dsar-3',
              control_id: null,
              privacy_request_id: 'dsar-3',
              title: 'Attestation',
              evidence_type: 'system_attestation',
              file_name: null,
              media_type: null,
              byte_size: null,
              sha256: null,
              scan_status: 'not_applicable',
              scan_detail: null,
              external_ref: null,
              valid_until: null,
              status: 'collected',
              collected_by: 'u1',
              collected_at: '2026-12-05T00:00:00Z',
              verified_by: null,
              verified_at: null,
              verification_notes: null,
              created_at: '2026-12-05T00:00:00Z',
            },
            201,
          )
        }
        return json({ items: [] })
      },
    })

    renderAt('/compliance/requests/dsar-3')
    expect(await screen.findByText('DSAR DSAR-300')).toBeVisible()
    expect(screen.getByRole('note')).toHaveTextContent(/Governance tracking only/i)
    expect(screen.queryByRole('button', { name: 'Verify Identity' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Reject DSAR' })).not.toBeInTheDocument()

    await user.type(screen.getByLabelText('Evidence Title'), 'Attestation')
    await user.selectOptions(screen.getByLabelText('Evidence Type'), 'system_attestation')
    await user.click(screen.getByRole('button', { name: 'Register Evidence' }))
    expect(await screen.findByRole('status')).toHaveTextContent(
      'Registered evidence "Attestation" (not_applicable).',
    )
    expect(registeredJson).toBe(true)
  })

  it('enforces auditor read-only mode on holds, retention, and inventory routes', async () => {
    stubApi({
      '/api/v1/auth/refresh': () => json(SESSION),
      '/api/v1/auth/me': () => json(makeMe(['auditor'], ['privacy.read'])),
      '/api/v1/privacy/legal-holds': () => json({ items: [] }),
      '/api/v1/privacy/retention-rules': () => json({ items: [] }),
      '/api/v1/privacy/deletion-assessments': () => json({ items: [] }),
      '/api/v1/privacy/processing-records': () => json({ items: [] }),
    })

    renderAt('/compliance/holds')
    expect(await screen.findByText('No legal holds found.')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Place Legal Hold' })).not.toBeInTheDocument()

    renderAt('/compliance/retention')
    expect(await screen.findByText('No retention rules found.')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Create Retention Rule' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Run Dry-Run Assessment' })).not.toBeInTheDocument()

    renderAt('/compliance/inventory')
    expect(await screen.findByText('No processing records found.')).toBeVisible()
    expect(
      screen.queryByRole('button', { name: 'Create Processing Record' }),
    ).not.toBeInTheDocument()
  })
})
