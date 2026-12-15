import { useCallback, useEffect, useRef, useState } from 'react'
import { apiFetch, API_BASE_URL, getAccessToken } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Button, Input, Modal, PageHeader } from '../../shared/theme'
import { uploadDocument } from './upload'

type Document = {
  id: string
  name: string
  description: string | null
  tags: string[]
  folder_id: string | null
  status: string
  current_version: number
  updated_at: string
  extraction_status?: string
  extraction_error?: string | null
  extraction_chunk_count?: number
  extraction_page_count?: number
}
type Folder = { id: string; name: string; parent_id: string | null }
type Version = { version_no: number; size_bytes: number; created_at: string }
type Share = { user_id: string; permission: string }
type Retention = {
  permanent_delete_eligible: boolean
  retention_eligible: boolean
  retention_reason: string | null
  legal_hold_blocked: boolean
  legal_hold_reason: string | null
  retention_expires_at: string | null
  permanent_delete_eligible_at: string | null
}
type Extraction = {
  extraction_status: string
  extraction_error: string | null
  extraction_chunk_count: number
  extraction_page_count: number
}

export function DocumentLibraryPage() {
  const { can } = useAuth()
  const [items, setItems] = useState<Document[]>([])
  const [folders, setFolders] = useState<Folder[]>([])
  const [selected, setSelected] = useState<Document | null>(null)
  const [versions, setVersions] = useState<Version[]>([])
  const [shares, setShares] = useState<Share[]>([])
  const [query, setQuery] = useState('')
  const [folder, setFolder] = useState('')
  const [status, setStatus] = useState('active')
  const [sort, setSort] = useState('recent')
  const [offset, setOffset] = useState(0)
  const [grid, setGrid] = useState(false)
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [loading, setLoading] = useState(true)
  const [detailsLoading, setDetailsLoading] = useState(false)
  const [detailsError, setDetailsError] = useState('')
  const [retention, setRetention] = useState<Retention | null>(null)
  const [extraction, setExtraction] = useState<Extraction | null>(null)
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState<number | null>(null)
  const [failedUpload, setFailedUpload] = useState<{ file: File; docId?: string } | null>(null)
  const [busyAction, setBusyAction] = useState(false)
  const loadSequence = useRef(0)

  // Folder management state
  const [editingFolderId, setEditingFolderId] = useState<string | null>(null)
  const [folderNameInput, setFolderNameInput] = useState('')
  const [deletingFolderId, setDeletingFolderId] = useState<string | null>(null)
  const [folderError, setFolderError] = useState('')
  const [folderBusy, setFolderBusy] = useState(false)

  // Extraction retry state
  const [retryingExtractionId, setRetryingExtractionId] = useState<string | null>(null)

  const load = useCallback(async () => {
    const sequence = ++loadSequence.current
    setError('')
    setLoading(true)
    const params = new URLSearchParams({ status, sort, limit: '50', offset: String(offset) })
    if (query.trim()) params.set('q', query.trim())
    if (folder) params.set('folder_id', folder)
    try {
      const [documents, folderResponse] = await Promise.all([
        apiFetch<{ items: Document[] }>(`/api/v1/documents?${params}`),
        apiFetch<{ items: Folder[] }>('/api/v1/documents/folders'),
      ])
      if (sequence === loadSequence.current) {
        setItems(documents.items)
        setFolders(folderResponse.items)
      }
    } catch (e) {
      if (sequence === loadSequence.current) setError((e as Error).message)
    } finally {
      if (sequence === loadSequence.current) setLoading(false)
    }
  }, [query, folder, status, sort, offset])

  const canRead = can('document.read')
  const canWrite = can('document.write')

  useEffect(() => {
    if (canRead) void load()
  }, [canRead, load])

  const open = async (doc: Document) => {
    setSelected(doc)
    setVersions([])
    setShares([])
    setRetention(null)
    setExtraction(null)
    setDetailsError('')
    setDetailsLoading(true)
    try {
      const [history, access, policy, extractionStatus] = await Promise.all([
        apiFetch<{ items: Version[] }>(`/api/v1/documents/${doc.id}/versions`),
        apiFetch<{ items: Share[] }>(`/api/v1/documents/${doc.id}/shares`),
        apiFetch<Retention>(`/api/v1/documents/${doc.id}/retention-check`),
        apiFetch<Extraction>(`/api/v1/documents/${doc.id}/extraction`),
      ])
      setVersions(history.items)
      setShares(access.items)
      setRetention(policy)
      setExtraction(extractionStatus)
    } catch (e) {
      setDetailsError((e as Error).message)
    } finally {
      setDetailsLoading(false)
    }
  }

  const act = async (task: () => Promise<unknown>) => {
    setError('')
    setMessage('')
    setBusyAction(true)
    try {
      await task()
      await load()
      if (selected) {
        try {
          await open(await apiFetch<Document>(`/api/v1/documents/${selected.id}`))
        } catch {
          setSelected(null)
        }
      }
      setMessage('Saved.')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setBusyAction(false)
    }
  }

  const upload = async (file: File, docId?: string) => {
    setError('')
    setMessage('')
    setUploading(true)
    setUploadProgress(0)
    setFailedUpload(null)
    const path = docId ? `/api/v1/documents/${docId}/versions` : '/api/v1/documents'
    try {
      await uploadDocument(path, file, docId ? null : folder || null, setUploadProgress)
      await load()
      if (docId && selected) await open(await apiFetch<Document>(`/api/v1/documents/${docId}`))
      setMessage('Upload complete.')
      setUploadProgress(null)
    } catch (e) {
      setFailedUpload({ file, docId })
      setError((e as Error).message)
    } finally {
      setUploading(false)
    }
  }

  // ---- Folder management ----

  const startCreateFolder = () => {
    setFolderError('')
    const name = window.prompt('Folder name')
    if (name !== null) void createFolder(name)
  }

  const createFolder = async (name: string) => {
    setFolderBusy(true)
    setFolderError('')
    try {
      await apiFetch('/api/v1/documents/folders', {
        method: 'POST',
        body: JSON.stringify({ name, parent_id: folder || null }),
      })
      await load()
      setMessage('Folder created.')
    } catch (e) {
      setFolderError((e as Error).message)
    } finally {
      setFolderBusy(false)
    }
  }

  const startRenameFolder = (folderItem: Folder) => {
    setFolderError('')
    setEditingFolderId(folderItem.id)
    setFolderNameInput(folderItem.name)
  }

  const saveRenameFolder = async () => {
    if (!editingFolderId) return
    const name = folderNameInput.trim()
    if (!name) {
      setFolderError('Folder name cannot be empty.')
      return
    }
    setFolderBusy(true)
    setFolderError('')
    try {
      await apiFetch(`/api/v1/documents/folders/${editingFolderId}`, {
        method: 'PATCH',
        body: JSON.stringify({ name }),
      })
      setEditingFolderId(null)
      setFolderNameInput('')
      await load()
      setMessage('Folder renamed.')
    } catch (e) {
      setFolderError((e as Error).message)
    } finally {
      setFolderBusy(false)
    }
  }

  const cancelRenameFolder = () => {
    setEditingFolderId(null)
    setFolderNameInput('')
    setFolderError('')
  }

  const requestDeleteFolder = (folderItem: Folder) => {
    setFolderError('')
    setDeletingFolderId(folderItem.id)
  }

  const confirmDeleteFolder = async () => {
    if (!deletingFolderId) return
    setFolderBusy(true)
    setFolderError('')
    try {
      await apiFetch(`/api/v1/documents/folders/${deletingFolderId}`, {
        method: 'DELETE',
      })
      setDeletingFolderId(null)
      await load()
      setMessage('Folder deleted.')
    } catch (e) {
      setFolderError((e as Error).message)
    } finally {
      setFolderBusy(false)
    }
  }

  const cancelDeleteFolder = () => {
    setDeletingFolderId(null)
    setFolderError('')
  }

  const retryExtraction = async (docId: string) => {
    setRetryingExtractionId(docId)
    try {
      await apiFetch(`/api/v1/documents/${docId}/extraction/retry`, {
        method: 'POST',
      })
      await load()
      if (selected?.id === docId) await open(await apiFetch<Document>(`/api/v1/documents/${docId}`))
      setMessage('Extraction retry requested.')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      setRetryingExtractionId(null)
    }
  }

  const refreshExtraction = async (docId: string) => {
    try {
      setExtraction(await apiFetch<Extraction>(`/api/v1/documents/${docId}/extraction`))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }

  const fileAction = async (doc: Document, preview = false) => {
    setError('')
    try {
      const response = await fetch(
        `${API_BASE_URL}/api/v1/documents/${doc.id}/${preview ? 'preview' : 'download'}`,
        { headers: { Authorization: `Bearer ${getAccessToken() ?? ''}` }, credentials: 'include' },
      )
      if (!response.ok) throw new Error(`File request failed (${response.status})`)
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement('a')
      link.href = url
      if (!preview) link.download = doc.name
      else link.target = '_blank'
      link.click()
      setTimeout(() => URL.revokeObjectURL(url), 60000)
    } catch (e) {
      setError((e as Error).message)
    }
  }

  if (!canRead) return <p role="alert">You do not have permission to read documents.</p>

  return (
    <section className="mx-auto max-w-7xl space-y-5">
      <PageHeader
        eyebrow="Rooman Trust · Documents"
        title="Document Library"
        description="Store, organize, review and share tenant documents."
      />
      {message && (
        <p role="status" className="rounded border p-3 text-sm">
          {message}
        </p>
      )}
      {error && (
        <p role="alert" className="rounded border p-3 text-sm text-[var(--color-danger-fg)]">
          {error}
        </p>
      )}
      {uploadProgress !== null && (
        <div role="status" className="rounded border p-3 text-sm">
          Uploading {uploadProgress}%
          <progress
            aria-label="Upload progress"
            max="100"
            value={uploadProgress}
            className="ml-3"
          />
        </div>
      )}
      {failedUpload && !uploading && (
        <Button type="button" onClick={() => void upload(failedUpload.file, failedUpload.docId)}>
          Retry failed upload
        </Button>
      )}
      <div className="flex flex-wrap gap-3 rounded border p-4">
        <input
          aria-label="Search documents"
          placeholder="Search document names"
          value={query}
          disabled={busyAction}
          onChange={(e) => {
            setQuery(e.target.value)
            setOffset(0)
          }}
          className="rounded border p-2"
        />
        <select
          aria-label="Folder"
          value={folder}
          disabled={busyAction}
          onChange={(e) => {
            setFolder(e.target.value)
            setOffset(0)
          }}
          className="rounded border p-2"
        >
          <option value="">All folders</option>
          {folders.map((f) => (
            <option key={f.id} value={f.id}>
              {f.name}
            </option>
          ))}
        </select>
        <select
          aria-label="Status"
          value={status}
          disabled={busyAction}
          onChange={(e) => {
            setStatus(e.target.value)
            setOffset(0)
            setSelected(null)
          }}
          className="rounded border p-2"
        >
          <option value="active">Active</option>
          <option value="archived">Archive</option>
          <option value="trash">Trash</option>
        </select>
        <select
          aria-label="Sort"
          value={sort}
          disabled={busyAction}
          onChange={(e) => {
            setSort(e.target.value)
            setOffset(0)
          }}
          className="rounded border p-2"
        >
          <option value="recent">Recent</option>
          <option value="name">Name</option>
        </select>
        <Button
          type="button"
          variant="ghost"
          disabled={busyAction}
          onClick={() => {
            setQuery('')
            setFolder('')
            setStatus('active')
            setSort('recent')
            setOffset(0)
          }}
        >
          Clear filters
        </Button>
        <Button type="button" onClick={() => setGrid(!grid)}>
          {grid ? 'List view' : 'Grid view'}
        </Button>
        {canWrite && (
          <>
            <label className="cursor-pointer rounded border p-2">
              Upload
              <input
                aria-label="Upload file"
                type="file"
                className="sr-only"
                disabled={uploading}
                onChange={(e) => {
                  const file = e.target.files?.[0]
                  if (file) void upload(file)
                  e.target.value = ''
                }}
              />
            </label>
            <Button type="button" disabled={folderBusy} onClick={startCreateFolder}>
              New folder
            </Button>
          </>
        )}
      </div>

      {folders.length > 0 && canWrite && (
        <div className="rounded border p-4">
          <h3 className="text-sm font-semibold mb-2">Folders</h3>
          <div className="space-y-2">
            {folders.map((f) => {
              const isEditing = editingFolderId === f.id
              return (
                <div key={f.id} className="flex items-center gap-3 rounded border p-3">
                  {isEditing ? (
                    <>
                      <Input
                        label="Folder name"
                        value={folderNameInput}
                        onChange={(e) => setFolderNameInput(e.target.value)}
                        error={folderError || undefined}
                        className="flex-1"
                      />
                      <div className="flex gap-2">
                        <Button
                          type="button"
                          size="sm"
                          disabled={folderBusy}
                          onClick={saveRenameFolder}
                        >
                          Save
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          onClick={cancelRenameFolder}
                        >
                          Cancel
                        </Button>
                      </div>
                    </>
                  ) : (
                    <>
                      <span className="flex-1 truncate">
                        {f.name}
                        {f.parent_id ? ' · (in folder)' : ''}
                      </span>
                      <div className="flex gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          onClick={() => void startRenameFolder(f)}
                        >
                          Rename
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="danger"
                          onClick={() => void requestDeleteFolder(f)}
                        >
                          Delete
                        </Button>
                      </div>
                    </>
                  )}
                </div>
              )
            })}
          </div>
        </div>
      )}

      {loading && <p role="status">Loading documents…</p>}
      {!loading && !error && (
        <p role="status">
          {items.length} results{offset > 0 ? ` from ${offset + 1}` : ''}
        </p>
      )}
      {!loading && (
        <div className={grid ? 'grid gap-3 sm:grid-cols-2 lg:grid-cols-3' : 'space-y-2'}>
          {items.map((doc) => (
            <article key={doc.id} className="rounded border p-4">
              <button className="font-semibold underline" onClick={() => void open(doc)}>
                {doc.name}
              </button>
              <p className="text-sm">
                Version {doc.current_version} · {doc.status}
              </p>
              <p className="text-xs">{doc.tags.join(', ')}</p>
              <div className="mt-2 flex gap-2">
                <Button type="button" onClick={() => void fileAction(doc, true)}>
                  Preview
                </Button>
                <Button type="button" onClick={() => void fileAction(doc)}>
                  Download
                </Button>
              </div>
            </article>
          ))}
          {items.length === 0 && !error && <p>No documents found for these filters.</p>}
        </div>
      )}
      {!loading && !error && (
        <div className="flex gap-2">
          <Button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - 50))}
          >
            Previous page
          </Button>
          <Button type="button" disabled={items.length < 50} onClick={() => setOffset(offset + 50)}>
            Next page
          </Button>
        </div>
      )}

      {selected && (
        <div className="rounded border p-4 space-y-3">
          <h2 className="text-lg font-semibold">{selected.name}</h2>
          {detailsLoading && <p role="status">Loading document details…</p>}
          {detailsError && <p role="alert">{detailsError}</p>}
          <p>{selected.description}</p>
          <p>Tags: {selected.tags.join(', ') || 'none'}</p>
          {retention && (
            <div className="rounded border p-3 text-sm">
              <h3 className="font-semibold">Retention and legal hold</h3>
              <p>
                Retention expires:{' '}
                {retention.retention_expires_at
                  ? new Date(retention.retention_expires_at).toLocaleString()
                  : 'No expiry set'}
              </p>
              <p>
                Permanent deletion eligible: {retention.permanent_delete_eligible ? 'Yes' : 'No'}
              </p>
              {retention.permanent_delete_eligible_at && (
                <p>
                  Eligible at: {new Date(retention.permanent_delete_eligible_at).toLocaleString()}
                </p>
              )}
              {retention.retention_reason && <p>{retention.retention_reason}</p>}
              <p>Legal hold: {retention.legal_hold_blocked ? 'Active' : 'None'}</p>
              {retention.legal_hold_reason && <p>{retention.legal_hold_reason}</p>}
            </div>
          )}
          {extraction && (
            <div className="flex items-center gap-2 text-sm">
              <span className="font-medium">Extraction:</span>
              <Button
                type="button"
                size="sm"
                variant="ghost"
                onClick={() => void refreshExtraction(selected.id)}
              >
                Refresh extraction status
              </Button>
              <span
                className={`px-2 py-0.5 rounded border ${
                  extraction.extraction_status === 'completed'
                    ? 'bg-[#2D7A3E]/10 text-[#2D7A3E] border-[#2D7A3E]/30'
                    : extraction.extraction_status === 'failed'
                      ? 'bg-[#E85338]/10 text-[#E85338] border-[#E85338]/30'
                      : 'bg-[#1A1C1E]/10 text-[#1A1C1E] border-[#1A1C1E]/30'
                }`}
              >
                {extraction.extraction_status}
              </span>
              {extraction.extraction_status === 'completed' && (
                <span>
                  · {extraction.extraction_chunk_count} chunks · {extraction.extraction_page_count}{' '}
                  pages
                </span>
              )}
              {extraction.extraction_status === 'failed' && extraction.extraction_error && (
                <span className="text-[var(--color-danger-fg)]">{extraction.extraction_error}</span>
              )}
              {extraction.extraction_status === 'failed' && canWrite && (
                <Button
                  type="button"
                  size="sm"
                  variant="ghost"
                  disabled={retryingExtractionId === selected.id || busyAction}
                  onClick={() => void retryExtraction(selected.id)}
                >
                  Retry extraction
                </Button>
              )}
            </div>
          )}
          <h3 className="font-semibold">Versions</h3>
          {!detailsLoading && !detailsError && versions.length === 0 && <p>No versions found.</p>}
          {versions.map((v) => (
            <div key={v.version_no} className="flex gap-3">
              <span>
                v{v.version_no} · {v.size_bytes} bytes · {new Date(v.created_at).toLocaleString()}
              </span>
              {canWrite && !detailsLoading && !detailsError && selected.status !== 'trash' && (
                <button
                  disabled={busyAction}
                  className="underline"
                  onClick={() =>
                    void act(() =>
                      apiFetch(
                        `/api/v1/documents/${selected.id}/versions/${v.version_no}/restore`,
                        { method: 'POST' },
                      ),
                    )
                  }
                >
                  Restore version {v.version_no}
                </button>
              )}
            </div>
          ))}
          {canWrite && !detailsLoading && !detailsError && selected.status !== 'trash' && (
            <div className="flex flex-wrap gap-2">
              <label className="cursor-pointer rounded border p-2">
                New version
                <input
                  aria-label="Upload new version"
                  type="file"
                  disabled={uploading}
                  className="sr-only"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    if (file) void upload(file, selected.id)
                    e.target.value = ''
                  }}
                />
              </label>
              <Button
                type="button"
                onClick={() => {
                  const name = window.prompt('New name', selected.name)
                  if (name)
                    void act(() =>
                      apiFetch(`/api/v1/documents/${selected.id}`, {
                        method: 'PATCH',
                        body: JSON.stringify({ name }),
                      }),
                    )
                }}
              >
                Rename
              </Button>
              <Button
                type="button"
                disabled={busyAction}
                onClick={() =>
                  void act(() =>
                    apiFetch(`/api/v1/documents/${selected.id}/trash`, { method: 'PATCH' }),
                  )
                }
              >
                Move to trash
              </Button>
              <Button
                type="button"
                onClick={() =>
                  void act(() =>
                    apiFetch(`/api/v1/documents/${selected.id}`, {
                      method: 'PATCH',
                      body: JSON.stringify({ status: 'archived' }),
                    }),
                  )
                }
              >
                Archive
              </Button>
            </div>
          )}
          {canWrite && !detailsLoading && !detailsError && selected.status === 'trash' && (
            <Button
              type="button"
              disabled={busyAction}
              onClick={() =>
                void act(() =>
                  apiFetch(`/api/v1/documents/${selected.id}/restore`, { method: 'PATCH' }),
                )
              }
            >
              Restore from trash
            </Button>
          )}
          {canWrite && !detailsLoading && !detailsError && (
            <div className="flex flex-wrap gap-2">
              <Button
                type="button"
                onClick={() => {
                  const tags = window.prompt('Comma-separated tags', selected.tags.join(', '))
                  if (tags !== null)
                    void act(() =>
                      apiFetch(`/api/v1/documents/${selected.id}`, {
                        method: 'PATCH',
                        body: JSON.stringify({
                          tags: tags
                            .split(',')
                            .map((t) => t.trim())
                            .filter(Boolean),
                        }),
                      }),
                    )
                }}
              >
                Edit tags
              </Button>
              <select
                aria-label="Move document"
                value={selected.folder_id ?? ''}
                onChange={(e) =>
                  void act(() =>
                    apiFetch(`/api/v1/documents/${selected.id}`, {
                      method: 'PATCH',
                      body: JSON.stringify({ folder_id: e.target.value || null }),
                    }),
                  )
                }
                className="rounded border p-2"
              >
                <option value="">Root folder</option>
                {folders.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.name}
                  </option>
                ))}
              </select>
              {selected.status === 'trash' && (
                <Button
                  type="button"
                  variant="danger"
                  disabled={busyAction || !retention?.permanent_delete_eligible}
                  onClick={() => {
                    if (
                      window.confirm(
                        'Permanently delete this document and all versions? This cannot be undone.',
                      )
                    )
                      void act(() =>
                        apiFetch(`/api/v1/documents/${selected.id}`, { method: 'DELETE' }),
                      )
                  }}
                >
                  Delete permanently
                </Button>
              )}
            </div>
          )}
          {can('document.share') && !detailsLoading && !detailsError && (
            <Button
              type="button"
              onClick={() => {
                const user_id = window.prompt('Member UUID')
                if (user_id)
                  void act(() =>
                    apiFetch(`/api/v1/documents/${selected.id}/shares`, {
                      method: 'POST',
                      body: JSON.stringify({ user_id, permission: 'read' }),
                    }),
                  )
              }}
            >
              Share with member
            </Button>
          )}
          {shares.map((s) => (
            <div key={s.user_id} className="flex gap-2 text-sm">
              <span>
                {s.user_id} · {s.permission}
              </span>
              {can('document.share') && (
                <button
                  className="underline"
                  onClick={() =>
                    void act(() =>
                      apiFetch(`/api/v1/documents/${selected.id}/shares/${s.user_id}`, {
                        method: 'DELETE',
                      }),
                    )
                  }
                >
                  Revoke
                </button>
              )}
            </div>
          ))}
        </div>
      )}

      {deletingFolderId && (
        <Modal open={!!deletingFolderId} onClose={cancelDeleteFolder} title="Delete folder?">
          <p className="mb-6">
            This folder will be permanently deleted. It must be empty (no documents or subfolders).
          </p>
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" size="sm" onClick={cancelDeleteFolder}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="danger"
              size="sm"
              disabled={folderBusy}
              onClick={confirmDeleteFolder}
            >
              Delete folder
            </Button>
          </div>
        </Modal>
      )}
      {folderError && (
        <p role="alert" className="rounded border p-3 text-sm text-[var(--color-danger-fg)]">
          {folderError}
        </p>
      )}
    </section>
  )
}
