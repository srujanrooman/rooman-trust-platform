import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { Button, IconForms, PageHeader, StatCard } from '../../shared/theme'
import { aiExtractDocument, aiGenerateForm, cloneFromTemplate, createForm, listForms } from './api'
import type { FormAudience, FormStatus, FormSummary } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

const DEFAULT_SCHEMA = {
  sections: [
    {
      key: 'general',
      title: 'General Information',
      fields: [
        {
          key: 'summary',
          label: 'Summary',
          type: 'text' as const,
          required: true,
        },
      ],
    },
  ],
}

export function FormsPage() {
  const { can } = useAuth()
  const qc = useQueryClient()
  const navigate = useNavigate()

  const canBuild = can('form.build')
  const canRead = can('form.read')
  const canSubmit = can('form.submit')
  const canReview = can('form.review')
  const hasAnyAccess = canBuild || canRead || canSubmit || canReview

  const [statusFilter, setStatusFilter] = useState<FormStatus | ''>('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [templateFilter, setTemplateFilter] = useState<'all' | 'templates' | 'forms'>('all')

  const [showCreate, setShowCreate] = useState(false)
  const [key, setKey] = useState('')
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [category, setCategory] = useState('general')
  const [audience, setAudience] = useState<FormAudience>('internal')
  const [isTemplate, setIsTemplate] = useState(false)

  const [cloneTarget, setCloneTarget] = useState<FormSummary | null>(null)
  const [cloneKey, setCloneKey] = useState('')
  const [cloneTitle, setCloneTitle] = useState('')
  const [cloneAudience, setCloneAudience] = useState<FormAudience>('internal')
  const [showAiPanel, setShowAiPanel] = useState(false)
  const [aiPrompt, setAiPrompt] = useState('')
  const [aiBusy, setAiBusy] = useState(false)
  const [feedback, setFeedback] = useState<string | null>(null)

  const filters = {
    status: statusFilter || undefined,
    category: categoryFilter.trim() || undefined,
    is_template: templateFilter === 'all' ? undefined : templateFilter === 'templates',
  }

  const formsQuery = useQuery({
    queryKey: ['forms', filters],
    queryFn: () => listForms(filters),
    enabled: hasAnyAccess,
  })

  const createMut = useMutation({
    mutationFn: () =>
      createForm({
        key: key.trim(),
        title: title.trim(),
        description: description.trim() || null,
        category: category.trim() || 'general',
        audience,
        is_template: isTemplate,
        schema: DEFAULT_SCHEMA,
      }),
    onSuccess: (created) => {
      void qc.invalidateQueries({ queryKey: ['forms'] })
      setShowCreate(false)
      setKey('')
      setTitle('')
      setDescription('')
      navigate(`/forms/${created.id}`)
    },
  })

  const cloneMut = useMutation({
    mutationFn: () => {
      if (!cloneTarget) throw new Error('No template selected')
      return cloneFromTemplate(cloneTarget.id, {
        key: cloneKey.trim(),
        title: cloneTitle.trim(),
        audience: cloneAudience,
      })
    },
    onSuccess: (cloned) => {
      void qc.invalidateQueries({ queryKey: ['forms'] })
      setCloneTarget(null)
      setCloneKey('')
      setCloneTitle('')
      setFeedback(`Cloned template into draft form "${cloned.title}".`)
      navigate(`/forms/${cloned.id}`)
    },
  })

  if (!hasAnyAccess) {
    return (
      <section>
        <h1 className="mb-2 text-2xl font-semibold">Forms</h1>
        <p role="alert" className="text-red-700">
          You do not have permission to view forms.
        </p>
      </section>
    )
  }

  const onCreate = (e: FormEvent) => {
    e.preventDefault()
    setFeedback(null)
    createMut.mutate()
  }

  const onClone = (e: FormEvent) => {
    e.preventDefault()
    setFeedback(null)
    cloneMut.mutate()
  }

  const items = formsQuery.data?.items ?? []

  const totalForms = items.length
  const publishedCount = items.filter((f) => f.status === 'published').length
  const draftCount = items.filter((f) => f.status === 'draft').length

  return (
    <section className="mx-auto max-w-7xl space-y-6">
      <PageHeader
        eyebrow="Rooman Trust · Dynamic Questionnaires"
        title="Forms"
        description="Manage dynamic forms, templates, and published versions."
        actions={
          <>
            {(canRead || canSubmit || canReview) && (
              <Link
                to="/form-submissions"
                className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-4 py-2 text-sm font-medium text-[var(--color-ink)] transition-colors hover:bg-[var(--color-surface-subtle)]"
              >
                Submissions Inbox
              </Link>
            )}
            {canRead && (
              <Link
                to="/forms/analytics"
                className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-4 py-2 text-sm font-medium text-[var(--color-ink)] transition-colors hover:bg-[var(--color-surface-subtle)]"
              >
                Analytics & Reports
              </Link>
            )}
            {canBuild && (
              <Link
                to="/forms/portal"
                className="rounded-[var(--radius-pill)] border border-[var(--color-border-strong)] bg-[var(--color-surface-elevated)] px-4 py-2 text-sm font-medium text-[var(--color-ink)] transition-colors hover:bg-[var(--color-surface-subtle)]"
              >
                Portal & API Keys
              </Link>
            )}
            {canBuild && (
              <>
                <Button type="button" variant="secondary" onClick={() => setShowAiPanel((v) => !v)}>
                  {showAiPanel ? 'Close AI Generator' : 'AI Form Generator'}
                </Button>
                <Button type="button" onClick={() => setShowCreate((v) => !v)}>
                  {showCreate ? 'Close Create Form' : 'New Form'}
                </Button>
              </>
            )}
          </>
        }
      />

      {showAiPanel && canBuild && (
        <div className="space-y-3 rounded border bg-white p-4">
          <h2 className="text-base font-semibold">AI Form Generator & Document-to-Form</h2>
          <p className="text-xs text-[var(--color-ink-muted)]">
            Creates a draft form for human review before publishing (never auto-published).
          </p>
          <div className="flex flex-wrap gap-2">
            <input
              value={aiPrompt}
              onChange={(e) => setAiPrompt(e.target.value)}
              placeholder="Describe fields (e.g. Vendor Name, Email, Phone, Tax ID, Consent)"
              className="flex-1 rounded border px-3 py-1.5 text-sm"
            />
            <Button
              type="button"
              size="sm"
              disabled={aiBusy || !aiPrompt.trim()}
              onClick={() => {
                setAiBusy(true)
                void aiGenerateForm({ prompt: aiPrompt.trim(), create_draft: true })
                  .then((res) => {
                    setFeedback(`Draft form "${res.title}" created (${res.provider_mode}).`)
                    setAiPrompt('')
                    void qc.invalidateQueries({ queryKey: ['forms'] })
                    if (res.draft_form?.id) navigate(`/forms/${res.draft_form.id}`)
                  })
                  .catch((e) => setFeedback(errText(e)))
                  .finally(() => setAiBusy(false))
              }}
            >
              Generate Draft Form
            </Button>
          </div>
          <div className="flex items-center gap-2 text-xs">
            <span>Or upload PDF/text to extract a draft form:</span>
            <input
              type="file"
              accept=".pdf,.txt"
              onChange={(e) => {
                const file = e.target.files?.[0]
                if (!file) return
                setAiBusy(true)
                void aiExtractDocument(file, true)
                  .then((res) => {
                    setFeedback(`Extracted draft form "${res.title}".`)
                    void qc.invalidateQueries({ queryKey: ['forms'] })
                    if (res.draft_form?.id) navigate(`/forms/${res.draft_form.id}`)
                  })
                  .catch((err) => setFeedback(errText(err)))
                  .finally(() => setAiBusy(false))
              }}
            />
          </div>
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-3">
        <StatCard
          label="Total Forms"
          value={formsQuery.isPending ? '…' : totalForms}
          hint="Tenant form definitions"
          accent="blue"
          icon={<IconForms className="h-5 w-5" />}
        />
        <StatCard
          label="Published"
          value={formsQuery.isPending ? '…' : publishedCount}
          hint="Live for submissions"
          accent="success"
        />
        <StatCard
          label="Drafts"
          value={formsQuery.isPending ? '…' : draftCount}
          hint="In builder"
          accent="warning"
        />
      </div>

      {feedback && (
        <div
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
        >
          {feedback}
        </div>
      )}

      {canBuild && showCreate && (
        <form onSubmit={onCreate} className="space-y-4 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Create Form</h2>
          {createMut.isError && (
            <p role="alert" className="text-sm text-red-700">
              {errText(createMut.error)}
            </p>
          )}
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="form-key" className="block text-sm font-medium">
                Key
              </label>
              <input
                id="form-key"
                required
                value={key}
                onChange={(e) => setKey(e.target.value)}
                placeholder="vendor_intake"
                className="mt-1 w-full rounded border px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="form-title" className="block text-sm font-medium">
                Title
              </label>
              <input
                id="form-title"
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Vendor Intake Form"
                className="mt-1 w-full rounded border px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="form-category" className="block text-sm font-medium">
                Category
              </label>
              <input
                id="form-category"
                value={category}
                onChange={(e) => setCategory(e.target.value)}
                className="mt-1 w-full rounded border px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="form-audience" className="block text-sm font-medium">
                Audience
              </label>
              <select
                id="form-audience"
                value={audience}
                onChange={(e) => setAudience(e.target.value as FormAudience)}
                className="mt-1 w-full rounded border px-3 py-2 text-sm"
              >
                <option value="internal">Internal</option>
                <option value="external">External</option>
                <option value="both">Both</option>
              </select>
            </div>
          </div>
          <div>
            <label htmlFor="form-desc" className="block text-sm font-medium">
              Description
            </label>
            <input
              id="form-desc"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              className="mt-1 w-full rounded border px-3 py-2 text-sm"
            />
          </div>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={isTemplate}
              onChange={(e) => setIsTemplate(e.target.checked)}
            />
            Save as reusable template
          </label>
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={createMut.isPending}
              className="rounded bg-brand px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
            >
              {createMut.isPending ? 'Creating…' : 'Create Form'}
            </button>
          </div>
        </form>
      )}

      {canBuild && cloneTarget && (
        <form onSubmit={onClone} className="space-y-4 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Clone Template: {cloneTarget.title}</h2>
          {cloneMut.isError && (
            <p role="alert" className="text-sm text-red-700">
              {errText(cloneMut.error)}
            </p>
          )}
          {showAiPanel && canBuild && (
            <div className="space-y-3 rounded border bg-white p-4">
              <h2 className="text-base font-semibold">AI Form Generator & Document-to-Form</h2>
              <p className="text-xs text-[var(--color-ink-muted)]">
                Creates a draft form for human review before publishing (never auto-published).
              </p>
              <div className="flex flex-wrap gap-2">
                <input
                  value={aiPrompt}
                  onChange={(e) => setAiPrompt(e.target.value)}
                  placeholder="Describe fields (e.g. Vendor Name, Email, Phone, Tax ID, Consent)"
                  className="flex-1 rounded border px-3 py-1.5 text-sm"
                />
                <Button
                  type="button"
                  size="sm"
                  disabled={aiBusy || !aiPrompt.trim()}
                  onClick={() => {
                    setAiBusy(true)
                    void aiGenerateForm({ prompt: aiPrompt.trim(), create_draft: true })
                      .then((res) => {
                        setFeedback(`Draft form "${res.title}" created (${res.provider_mode}).`)
                        setAiPrompt('')
                        void qc.invalidateQueries({ queryKey: ['forms'] })
                        if (res.draft_form?.id) navigate(`/forms/${res.draft_form.id}`)
                      })
                      .catch((e) => setFeedback(errText(e)))
                      .finally(() => setAiBusy(false))
                  }}
                >
                  Generate Draft Form
                </Button>
              </div>
              <div className="flex items-center gap-2 text-xs">
                <span>Or upload PDF/text to extract a draft form:</span>
                <input
                  type="file"
                  accept=".pdf,.txt"
                  onChange={(e) => {
                    const file = e.target.files?.[0]
                    if (!file) return
                    setAiBusy(true)
                    void aiExtractDocument(file, true)
                      .then((res) => {
                        setFeedback(`Extracted draft form "${res.title}".`)
                        void qc.invalidateQueries({ queryKey: ['forms'] })
                        if (res.draft_form?.id) navigate(`/forms/${res.draft_form.id}`)
                      })
                      .catch((err) => setFeedback(errText(err)))
                      .finally(() => setAiBusy(false))
                  }}
                />
              </div>
            </div>
          )}

          <div className="grid gap-4 sm:grid-cols-3">
            <div>
              <label htmlFor="clone-key" className="block text-sm font-medium">
                New Key
              </label>
              <input
                id="clone-key"
                required
                value={cloneKey}
                onChange={(e) => setCloneKey(e.target.value)}
                className="mt-1 w-full rounded border px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="clone-title" className="block text-sm font-medium">
                New Title
              </label>
              <input
                id="clone-title"
                required
                value={cloneTitle}
                onChange={(e) => setCloneTitle(e.target.value)}
                className="mt-1 w-full rounded border px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label htmlFor="clone-audience" className="block text-sm font-medium">
                Audience
              </label>
              <select
                id="clone-audience"
                value={cloneAudience}
                onChange={(e) => setCloneAudience(e.target.value as FormAudience)}
                className="mt-1 w-full rounded border px-3 py-2 text-sm"
              >
                <option value="internal">Internal</option>
                <option value="external">External</option>
                <option value="both">Both</option>
              </select>
            </div>
          </div>
          <div className="flex gap-2">
            <button
              type="submit"
              disabled={cloneMut.isPending}
              className="rounded bg-brand px-4 py-2 text-sm font-medium text-white disabled:opacity-60"
            >
              {cloneMut.isPending ? 'Cloning…' : 'Confirm Clone'}
            </button>
            <button
              type="button"
              onClick={() => setCloneTarget(null)}
              className="rounded border px-4 py-2 text-sm"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      <div className="flex flex-wrap gap-3 rounded border bg-white p-4">
        <div>
          <label htmlFor="filter-status" className="block text-xs font-medium text-slate-600">
            Status
          </label>
          <select
            id="filter-status"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value as FormStatus | '')}
            className="mt-1 rounded border px-2 py-1.5 text-sm"
          >
            <option value="">All statuses</option>
            <option value="draft">Draft</option>
            <option value="published">Published</option>
            <option value="archived">Archived</option>
          </select>
        </div>
        <div>
          <label htmlFor="filter-category" className="block text-xs font-medium text-slate-600">
            Category
          </label>
          <input
            id="filter-category"
            value={categoryFilter}
            onChange={(e) => setCategoryFilter(e.target.value)}
            placeholder="All categories"
            className="mt-1 rounded border px-2 py-1.5 text-sm"
          />
        </div>
        <div>
          <label htmlFor="filter-template" className="block text-xs font-medium text-slate-600">
            Kind
          </label>
          <select
            id="filter-template"
            value={templateFilter}
            onChange={(e) => setTemplateFilter(e.target.value as 'all' | 'templates' | 'forms')}
            className="mt-1 rounded border px-2 py-1.5 text-sm"
          >
            <option value="all">All</option>
            <option value="forms">Forms only</option>
            <option value="templates">Templates only</option>
          </select>
        </div>
      </div>

      {formsQuery.isPending && <p className="text-sm text-slate-600">Loading forms…</p>}

      {formsQuery.isError && (
        <div
          role="alert"
          className="flex items-center justify-between rounded border border-red-200 bg-red-50 p-4 text-sm text-red-800"
        >
          <span>{errText(formsQuery.error)}</span>
          <button
            type="button"
            onClick={() => void formsQuery.refetch()}
            className="rounded border border-red-300 bg-white px-3 py-1 font-medium text-red-800"
          >
            Retry
          </button>
        </div>
      )}

      {formsQuery.isSuccess && items.length === 0 && (
        <div className="rounded border bg-white p-6 text-center text-sm text-slate-600">
          No forms found.
        </div>
      )}

      {formsQuery.isSuccess && items.length > 0 && (
        <div className="overflow-x-auto rounded border bg-white">
          <table className="w-full text-left text-sm">
            <thead className="border-b bg-slate-50 text-xs uppercase text-slate-600">
              <tr>
                <th className="px-4 py-3">Title</th>
                <th className="px-4 py-3">Key</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">Audience</th>
                <th className="px-4 py-3">Status</th>
                <th className="px-4 py-3">Version</th>
                <th className="px-4 py-3">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {items.map((f) => (
                <tr key={f.id}>
                  <td className="px-4 py-3 font-medium">
                    <Link to={`/forms/${f.id}`} className="text-brand underline">
                      {f.title}
                    </Link>
                    {f.is_template && (
                      <span className="ml-2 rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-700">
                        Template
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3 font-mono text-xs">{f.key}</td>
                  <td className="px-4 py-3">{f.category}</td>
                  <td className="px-4 py-3">{f.audience}</td>
                  <td className="px-4 py-3">
                    <span className="rounded bg-slate-100 px-2 py-0.5 text-xs font-medium">
                      {f.status}
                    </span>
                  </td>
                  <td className="px-4 py-3">v{f.current_version_no}</td>
                  <td className="px-4 py-3">
                    <div className="flex flex-wrap gap-2">
                      <Link to={`/forms/${f.id}`} className="text-xs underline">
                        {canBuild ? 'Open Builder' : 'View'}
                      </Link>
                      {canSubmit && f.status === 'published' && (
                        <Link to={`/forms/${f.id}/submit`} className="text-xs text-brand underline">
                          Fill Form
                        </Link>
                      )}
                      {canBuild && f.is_template && f.status !== 'archived' && (
                        <button
                          type="button"
                          onClick={() => {
                            setCloneTarget(f)
                            setCloneKey(`${f.key}_copy`)
                            setCloneTitle(`${f.title} Copy`)
                            setCloneAudience(f.audience)
                          }}
                          className="text-xs text-brand underline"
                        >
                          Clone
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  )
}
