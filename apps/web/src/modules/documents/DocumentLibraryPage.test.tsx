import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { createMemoryRouter, RouterProvider } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { routes } from '../../app/App'
import { setAccessToken } from '../../services/api'
import { AuthProvider } from '../../services/auth'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SESSION = { access_token: 'tok', expires_in: 900, tenant_id: 't1', organizations: [] }
const me = (permissions: string[], roles: string[] = [], isPlatformAdmin = false) => ({
  user: { id: 'u1', email: 'u@acme.test', display_name: 'User', email_verified: true },
  tenant: { id: 't1', name: 'Acme', slug: 'acme' },
  roles,
  permissions,
  is_platform_admin: isPlatformAdmin,
})

type FetchMock = (url: string, init?: RequestInit) => Response | Promise<Response>

function stubApi(handlers: Record<string, FetchMock>) {
  const fn = vi.fn((input: RequestInfo | URL, init?: RequestInit) => {
    const raw = typeof input === 'string' ? input : input.toString()
    const path = raw.replace(/^https?:\/\/[^/]+/, '')
    if (path === '/api/v1/auth/refresh') return Promise.resolve(json(SESSION))
    const key = Object.keys(handlers).find((k) => path === k || path.startsWith(k + '?'))
    if (key) return Promise.resolve(handlers[key]!(path, init))
    return Promise.resolve(json({ title: `Unhandled ${path}` }, 404))
  })
  vi.stubGlobal('fetch', fn)
  return fn
}

function renderAt(path: string) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const router = createMemoryRouter(routes, { initialEntries: [path] })
  return {
    router,
    ...render(
      <QueryClientProvider client={qc}>
        <AuthProvider>
          <RouterProvider router={router} />
        </AuthProvider>
      </QueryClientProvider>,
    ),
  }
}

describe('DocumentLibraryPage folder workflows', () => {
  beforeEach(() => setAccessToken('tok'))
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it('creates, renames, and deletes folders through the API', async () => {
    const user = userEvent.setup()
    let createdFolder: { name: string; parent_id: string | null } | null = null
    let renamedPayload: Record<string, unknown> | null = null
    let deletedFolderId: string | null = null

    vi.stubGlobal('prompt', () => 'Invoices')
    vi.stubGlobal('confirm', () => true)

    const folders = [
      { id: 'f1', name: 'Policies', parent_id: null },
      { id: 'f2', name: 'Contracts', parent_id: 'f1' },
    ]

    stubApi({
      '/api/v1/auth/me': () => json(me(['document.read', 'document.write'])),
      '/api/v1/documents': () => json({ items: [] }),
      '/api/v1/documents/folders': (_path, init) => {
        if (init?.method === 'POST') {
          createdFolder = JSON.parse(String(init.body)) as {
            name: string
            parent_id: string | null
          }
          const id = 'f3'
          return json(
            { id, name: String(createdFolder.name), parent_id: createdFolder.parent_id },
            201,
          )
        }
        return json({ items: folders })
      },
      '/api/v1/documents/folders/f2': (_path, init) => {
        if (init?.method === 'PATCH') {
          renamedPayload = JSON.parse(String(init.body)) as Record<string, unknown>
          return json({ id: 'f2', name: String(renamedPayload.name), parent_id: 'f1' }, 200)
        }
        if (init?.method === 'DELETE') {
          deletedFolderId = 'f2'
          return new Response(null, { status: 204 })
        }
        return json({ title: 'not found' }, 404)
      },
    })

    renderAt('/documents')

    // Folders load asynchronously (after auth completes)
    await waitFor(() => expect(screen.getAllByText('Policies').length).toBeGreaterThanOrEqual(1), {
      timeout: 5000,
    })

    // Create folder via prompt
    await user.click(await screen.findByRole('button', { name: 'New folder' }))

    await waitFor(() => expect(createdFolder?.name).toBe('Invoices'))
    expect(createdFolder!.parent_id).toBeNull()

    // Rename folder
    const contractsRow = within(screen.getByText('Contracts · (in folder)').closest('div')!)
    await user.click(contractsRow.getByRole('button', { name: 'Rename' }))
    const nameInput = screen.getByLabelText(/Folder name/i) as HTMLInputElement
    expect(nameInput.value).toBe('Contracts')
    fireEvent.change(nameInput, { target: { value: 'Legal Contracts' } })
    await user.click(screen.getByRole('button', { name: 'Save' }))

    await waitFor(() => expect(renamedPayload?.name).toBe('Legal Contracts'))
    expect(screen.queryByLabelText(/Folder name/i)).toBeNull()

    // Delete folder
    const contractsRow2 = within(screen.getByText('Contracts · (in folder)').closest('div')!)
    await user.click(contractsRow2.getByRole('button', { name: 'Delete' }))
    await user.click(await screen.findByRole('button', { name: 'Delete folder' }))

    await waitFor(() => expect(deletedFolderId).toBe('f2'))
  })

  it('rejects empty folder name on rename', async () => {
    const user = userEvent.setup()
    stubApi({
      '/api/v1/auth/me': () => json(me(['document.read', 'document.write'])),
      '/api/v1/documents': () => json({ items: [] }),
      '/api/v1/documents/folders': () =>
        json({ items: [{ id: 'f1', name: 'Policies', parent_id: null }] }),
      '/api/v1/documents/folders/f1': () => json({ title: 'validation failed' }, 422),
    })

    renderAt('/documents')

    await waitFor(() => expect(screen.getAllByText('Policies').length).toBeGreaterThanOrEqual(1), {
      timeout: 5000,
    })

    await user.click(await screen.findByRole('button', { name: 'Rename' }))
    const nameInput = screen.getByLabelText(/Folder name/i) as HTMLInputElement
    fireEvent.change(nameInput, { target: { value: '   ' } })
    await user.click(screen.getByRole('button', { name: 'Save' }))

    const errors = await screen.findAllByText(/Folder name cannot be empty/i)
    expect(errors.length).toBeGreaterThanOrEqual(1)
    expect(screen.getByLabelText(/Folder name/i)).toBeVisible()
  })

  it('hides folder management without document.write permission', async () => {
    stubApi({
      '/api/v1/auth/me': () => json(me(['document.read'])),
      '/api/v1/documents/folders': () => json({ items: [] }),
    })

    renderAt('/documents')

    expect(screen.queryByRole('button', { name: 'New folder' })).toBeNull()
  })
})

const documentItem = {
  id: 'd1',
  name: 'Policy.pdf',
  description: null,
  tags: ['legal'],
  folder_id: null,
  status: 'active',
  current_version: 2,
  updated_at: '2026-01-01T00:00:00Z',
}
const versionItems = [
  { version_no: 2, size_bytes: 200, created_at: '2026-01-01T00:00:00Z' },
  { version_no: 1, size_bytes: 100, created_at: '2025-01-01T00:00:00Z' },
]
const retention = {
  permanent_delete_eligible: true,
  retention_eligible: true,
  retention_reason: null,
  legal_hold_blocked: false,
  legal_hold_reason: null,
  retention_expires_at: '2025-12-01T00:00:00Z',
  permanent_delete_eligible_at: '2025-12-01T00:00:00Z',
}

function documentHandlers(overrides: Record<string, FetchMock> = {}) {
  return {
    '/api/v1/auth/me': () => json(me(['document.read', 'document.write', 'document.share'])),
    '/api/v1/documents': () => json({ items: [documentItem] }),
    '/api/v1/documents/folders': () =>
      json({ items: [{ id: 'f1', name: 'Legal', parent_id: null }] }),
    '/api/v1/documents/d1': () => json(documentItem),
    '/api/v1/documents/d1/versions': () => json({ items: versionItems }),
    '/api/v1/documents/d1/shares': () => json({ items: [] }),
    '/api/v1/documents/d1/retention-check': () => json(retention),
    '/api/v1/documents/d1/extraction': () =>
      json({
        extraction_status: 'completed',
        extraction_error: null,
        extraction_chunk_count: 4,
        extraction_page_count: 2,
      }),
    ...overrides,
  }
}

describe('DocumentLibraryPage phase 5 workflows', () => {
  beforeEach(() => setAccessToken('tok'))
  afterEach(() => {
    cleanup()
    vi.unstubAllGlobals()
  })

  it('shows loading, empty results, filter requests, and a recoverable list error', async () => {
    const user = userEvent.setup()
    let fail = false
    let lastPath = ''
    let finishFirst: ((response: Response) => void) | undefined
    let first = true
    stubApi(
      documentHandlers({
        '/api/v1/documents': (path) => {
          lastPath = path
          if (first) {
            first = false
            return new Promise<Response>((resolve) => {
              finishFirst = resolve
            })
          }
          return fail ? json({ detail: 'Search unavailable' }, 503) : json({ items: [] })
        },
      }),
    )
    renderAt('/documents')
    expect(await screen.findByText('Loading documents…')).toBeVisible()
    await waitFor(() => expect(finishFirst).toBeDefined())
    finishFirst!(json({ items: [] }))
    expect(await screen.findByText('No documents found for these filters.')).toBeVisible()
    await user.selectOptions(screen.getByLabelText('Status'), 'trash')
    await user.selectOptions(screen.getByLabelText('Folder'), 'f1')
    await user.selectOptions(screen.getByLabelText('Sort'), 'name')
    await user.type(screen.getByLabelText('Search documents'), 'Policy')
    await waitFor(() => expect(lastPath).toContain('q=Policy'))
    expect(lastPath).toContain('status=trash')
    expect(lastPath).toContain('folder_id=f1')
    expect(lastPath).toContain('sort=name')
    fail = true
    await user.click(screen.getByRole('button', { name: 'Clear filters' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Search unavailable')
    expect(screen.queryByText('No documents found for these filters.')).toBeNull()
  })

  it('blocks unauthorized access before requesting documents', async () => {
    const fetchMock = stubApi({ '/api/v1/auth/me': () => json(me([])) })
    renderAt('/documents')
    expect(await screen.findByRole('alert')).toHaveTextContent('do not have permission')
    expect(fetchMock.mock.calls.some(([url]) => String(url).includes('/api/v1/documents'))).toBe(
      false,
    )
  })

  it('loads version history, restores an older version, and reports restore errors', async () => {
    const user = userEvent.setup()
    let restoreStatus = 200
    let restoreCalls = 0
    stubApi(
      documentHandlers({
        '/api/v1/documents/d1/versions/1/restore': () => {
          restoreCalls++
          return restoreStatus === 200
            ? json({ id: 'd1' })
            : json({ detail: 'Restore denied' }, restoreStatus)
        },
      }),
    )
    renderAt('/documents')
    await user.click(await screen.findByRole('button', { name: 'Policy.pdf' }))
    expect(await screen.findByText(/v1 · 100 bytes/)).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Restore version 1' }))
    await waitFor(() => expect(restoreCalls).toBe(1))
    expect(await screen.findByText('Saved.')).toBeVisible()
    restoreStatus = 403
    await user.click(screen.getByRole('button', { name: 'Restore version 1' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Restore denied')
  })

  it('uses trash and restore endpoints and blocks deletion under legal hold', async () => {
    const user = userEvent.setup()
    const calls: string[] = []
    let status = 'active'
    stubApi(
      documentHandlers({
        '/api/v1/documents': () => json({ items: [{ ...documentItem, status }] }),
        '/api/v1/documents/d1': () => json({ ...documentItem, status }),
        '/api/v1/documents/d1/trash': (_path, init) => {
          calls.push(String(init?.method) + ' trash')
          status = 'trash'
          return json({ ...documentItem, status })
        },
        '/api/v1/documents/d1/restore': (_path, init) => {
          calls.push(String(init?.method) + ' restore')
          status = 'active'
          return json({ ...documentItem, status })
        },
        '/api/v1/documents/d1/retention-check': () =>
          json({
            ...retention,
            permanent_delete_eligible: false,
            legal_hold_blocked: true,
            legal_hold_reason: 'Active legal hold',
          }),
      }),
    )
    renderAt('/documents')
    await user.click(await screen.findByRole('button', { name: 'Policy.pdf' }))
    expect(await screen.findByText('Active legal hold')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Move to trash' }))
    await waitFor(() => expect(calls).toContain('PATCH trash'))
    await user.selectOptions(screen.getByLabelText('Status'), 'trash')
    await user.click(await screen.findByRole('button', { name: 'Policy.pdf' }))
    expect(await screen.findByRole('button', { name: 'Delete permanently' })).toBeDisabled()
    await user.click(screen.getByRole('button', { name: 'Restore from trash' }))
    await waitFor(() => expect(calls).toContain('PATCH restore'))
  })

  it('confirms eligible permanent deletion and handles a server refusal', async () => {
    const user = userEvent.setup()
    let deleteStatus = 409
    let deletes = 0
    vi.stubGlobal('confirm', () => true)
    stubApi(
      documentHandlers({
        '/api/v1/documents': () => json({ items: [{ ...documentItem, status: 'trash' }] }),
        '/api/v1/documents/d1': (_path, init) => {
          if (init?.method === 'DELETE') {
            deletes++
            return deleteStatus === 204
              ? new Response(null, { status: 204 })
              : json({ detail: 'Retention changed' }, deleteStatus)
          }
          return json({ ...documentItem, status: 'trash' })
        },
      }),
    )
    renderAt('/documents')
    await user.click(await screen.findByRole('button', { name: 'Policy.pdf' }))
    await user.click(await screen.findByRole('button', { name: 'Delete permanently' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Retention changed')
    expect(deletes).toBe(1)
    deleteStatus = 204
    await user.click(screen.getByRole('button', { name: 'Delete permanently' }))
    await waitFor(() => expect(deletes).toBe(2))
    expect(await screen.findByText('Saved.')).toBeVisible()
  })

  it('shows extraction failure and retries through the API', async () => {
    const user = userEvent.setup()
    let retries = 0
    stubApi(
      documentHandlers({
        '/api/v1/documents/d1/extraction': () =>
          json({
            extraction_status: retries ? 'pending' : 'failed',
            extraction_error: retries ? null : 'Worker failed',
            extraction_chunk_count: 0,
            extraction_page_count: 0,
          }),
        '/api/v1/documents/d1/extraction/retry': () => {
          retries++
          return json({ extraction_status: 'pending' })
        },
      }),
    )
    renderAt('/documents')
    await user.click(await screen.findByRole('button', { name: 'Policy.pdf' }))
    expect(await screen.findByText('Worker failed')).toBeVisible()
    await user.click(screen.getByRole('button', { name: 'Retry extraction' }))
    await waitFor(() => expect(retries).toBe(1))
    expect(await screen.findByText('pending')).toBeVisible()
  })

  it('reports real upload progress, failure, and retries the same file', async () => {
    const user = userEvent.setup()
    let attempts = 0
    let sentFile = ''
    class UploadRequest {
      upload = { onprogress: null as ((event: ProgressEvent) => void) | null }
      onload: (() => void) | null = null
      onerror: (() => void) | null = null
      onabort: (() => void) | null = null
      status = 0
      responseText = ''
      open(method: string, url: string) {
        void method
        void url
      }
      setRequestHeader(name: string, value: string) {
        void name
        void value
      }
      send(body: FormData) {
        attempts++
        sentFile = (body.get('file') as File).name
        this.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 2 } as ProgressEvent)
        this.status = attempts === 1 ? 503 : 201
        this.responseText =
          attempts === 1 ? JSON.stringify({ detail: 'Scanner unavailable' }) : '{}'
        this.onload?.()
      }
    }
    vi.stubGlobal('XMLHttpRequest', UploadRequest)
    stubApi(documentHandlers())
    renderAt('/documents')
    await screen.findByText('Policy.pdf')
    fireEvent.change(screen.getByLabelText('Upload file'), {
      target: { files: [new File(['safe'], 'new.pdf', { type: 'application/pdf' })] },
    })
    expect(await screen.findByRole('alert')).toHaveTextContent('Scanner unavailable')
    expect(screen.getByLabelText('Upload progress')).toHaveValue(50)
    await user.click(screen.getByRole('button', { name: 'Retry failed upload' }))
    await waitFor(() => expect(attempts).toBe(2))
    expect(sentFile).toBe('new.pdf')
    expect(await screen.findByText('Upload complete.')).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Retry failed upload' })).toBeNull()
  })

  it('shows empty version history and an authorization error from detail APIs', async () => {
    const user = userEvent.setup()
    let denied = false
    stubApi(
      documentHandlers({
        '/api/v1/documents/d1/versions': () =>
          denied ? json({ detail: 'Access denied' }, 403) : json({ items: [] }),
      }),
    )
    renderAt('/documents')
    await user.click(await screen.findByRole('button', { name: 'Policy.pdf' }))
    expect(await screen.findByText('No versions found.')).toBeVisible()
    denied = true
    await user.click(screen.getByRole('button', { name: 'Policy.pdf' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Access denied')
    expect(screen.queryByText('No versions found.')).toBeNull()
  })
})
