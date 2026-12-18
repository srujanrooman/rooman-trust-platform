import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { Link, useParams } from 'react-router-dom'
import { apiFetch, ApiError, postJson } from '../../services/api'
import { useAuth } from '../../services/auth'
import {
  archiveForm,
  createNewVersion,
  disablePublicLink,
  downloadFormPdf,
  enablePublicLink,
  getForm,
  publishForm,
  saveDraftVersion,
  updateForm,
} from './api'
import type {
  ConditionLeaf,
  ConditionNode,
  ConditionOp,
  FieldType,
  FormAudience,
  FormField,
  FormSchema,
  FormSection,
  PublicLinkResult,
} from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

const FIELD_TYPES: FieldType[] = [
  'text',
  'textarea',
  'number',
  'date',
  'time',
  'datetime',
  'boolean',
  'select',
  'radio',
  'multiselect',
  'email',
  'phone',
  'url',
  'address',
  'rating',
  'signature',
  'file',
  'heading',
  'divider',
  'page_break',
  'formula',
  'office_use',
]

const CONDITION_OPS: ConditionOp[] = ['eq', 'neq', 'in', 'not_in', 'contains', 'is_set', 'is_empty']

interface ConditionEditorProps {
  label: string
  value: ConditionNode | null | undefined
  availableFields: string[]
  fieldTypes: Record<string, FieldType>
  disabled: boolean
  onChange: (next: ConditionNode | null) => void
}

function normalizeConditionGroup(node: ConditionNode): {
  mode: 'all' | 'any'
  clauses: ConditionLeaf[]
} {
  if ('all' in node) {
    return {
      mode: 'all',
      clauses: node.all.filter((c): c is ConditionLeaf => 'field' in c),
    }
  }
  if ('any' in node) {
    return {
      mode: 'any',
      clauses: node.any.filter((c): c is ConditionLeaf => 'field' in c),
    }
  }
  return { mode: 'all', clauses: [node] }
}

function buildConditionNode(mode: 'all' | 'any', clauses: ConditionLeaf[]): ConditionNode | null {
  if (clauses.length === 0) return null
  if (clauses.length === 1) return clauses[0] ?? null
  return mode === 'all' ? { all: clauses } : { any: clauses }
}

function ConditionEditor({
  label,
  value,
  availableFields,
  fieldTypes,
  disabled,
  onChange,
}: ConditionEditorProps) {
  const parsed = value ? normalizeConditionGroup(value) : { mode: 'all' as const, clauses: [] }

  const addClause = () => {
    const firstField = availableFields[0] ?? ''
    if (!firstField) return
    const defaultVal = fieldTypes[firstField] === 'boolean' ? true : ''
    const next = [...parsed.clauses, { field: firstField, op: 'eq' as const, value: defaultVal }]
    onChange(buildConditionNode(parsed.mode, next))
  }

  const updateClause = (idx: number, patch: Partial<ConditionLeaf>) => {
    const next = parsed.clauses.map((c, i) => {
      if (i !== idx) return c
      const updated = { ...c, ...patch }
      if (updated.op === 'is_set' || updated.op === 'is_empty') {
        delete updated.value
      } else if (
        fieldTypes[updated.field] === 'boolean' &&
        (updated.op === 'eq' || updated.op === 'neq') &&
        typeof updated.value !== 'boolean'
      ) {
        updated.value = updated.value === 'false' ? false : true
      }
      return updated
    })
    onChange(buildConditionNode(parsed.mode, next))
  }

  const removeClause = (idx: number) => {
    const next = parsed.clauses.filter((_, i) => i !== idx)
    onChange(buildConditionNode(parsed.mode, next))
  }

  return (
    <div className="space-y-2 rounded border border-slate-200 bg-slate-50 p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="text-xs font-medium text-slate-700">{label}</span>
        {!disabled && (
          <div className="flex items-center gap-2">
            {parsed.clauses.length > 1 && (
              <select
                aria-label={`${label} combinator`}
                value={parsed.mode}
                onChange={(e) =>
                  onChange(buildConditionNode(e.target.value as 'all' | 'any', parsed.clauses))
                }
                className="rounded border bg-white px-2 py-1 text-xs"
              >
                <option value="all">Match ALL (AND)</option>
                <option value="any">Match ANY (OR)</option>
              </select>
            )}
            <button
              type="button"
              disabled={availableFields.length === 0}
              onClick={addClause}
              className="rounded border bg-white px-2 py-1 text-xs disabled:opacity-50"
            >
              Add rule
            </button>
          </div>
        )}
      </div>

      {parsed.clauses.length === 0 ? (
        <p className="text-xs text-slate-500">Always active (no condition).</p>
      ) : (
        <div className="space-y-2">
          {parsed.clauses.map((clause, idx) => (
            <div key={idx} className="flex flex-wrap items-center gap-2">
              <select
                aria-label={`${label} field ${idx + 1}`}
                disabled={disabled}
                value={clause.field}
                onChange={(e) => updateClause(idx, { field: e.target.value })}
                className="rounded border bg-white px-2 py-1 text-xs"
              >
                {availableFields.map((fk) => (
                  <option key={fk} value={fk}>
                    {fk}
                  </option>
                ))}
              </select>
              <select
                aria-label={`${label} operator ${idx + 1}`}
                disabled={disabled}
                value={clause.op}
                onChange={(e) => updateClause(idx, { op: e.target.value as ConditionOp })}
                className="rounded border bg-white px-2 py-1 text-xs"
              >
                {CONDITION_OPS.map((op) => (
                  <option key={op} value={op}>
                    {op}
                  </option>
                ))}
              </select>
              {clause.op !== 'is_set' &&
                clause.op !== 'is_empty' &&
                (fieldTypes[clause.field] === 'boolean' &&
                (clause.op === 'eq' || clause.op === 'neq') ? (
                  <select
                    aria-label={`${label} value ${idx + 1}`}
                    disabled={disabled}
                    value={clause.value === false ? 'false' : 'true'}
                    onChange={(e) => updateClause(idx, { value: e.target.value === 'true' })}
                    className="rounded border bg-white px-2 py-1 text-xs"
                  >
                    <option value="true">true</option>
                    <option value="false">false</option>
                  </select>
                ) : (
                  <input
                    aria-label={`${label} value ${idx + 1}`}
                    disabled={disabled}
                    value={
                      Array.isArray(clause.value)
                        ? clause.value.join(', ')
                        : String(clause.value ?? '')
                    }
                    onChange={(e) => {
                      const raw = e.target.value
                      const val =
                        clause.op === 'in' || clause.op === 'not_in'
                          ? raw
                              .split(',')
                              .map((s) => s.trim())
                              .filter(Boolean)
                          : raw
                      updateClause(idx, { value: val })
                    }}
                    placeholder={clause.op === 'in' || clause.op === 'not_in' ? 'a, b' : 'value'}
                    className="rounded border bg-white px-2 py-1 text-xs"
                  />
                ))}
              {!disabled && (
                <button
                  type="button"
                  onClick={() => removeClause(idx)}
                  className="text-xs text-red-700 underline"
                >
                  Remove
                </button>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export function FormBuilderPage() {
  const { id } = useParams<{ id: string }>()
  const { can } = useAuth()
  const qc = useQueryClient()

  const canBuild = can('form.build')
  const canRead = can('form.read')
  const canSubmit = can('form.submit')

  const formQuery = useQuery({
    queryKey: ['form', id],
    queryFn: () => getForm(id!),
    enabled: Boolean(id),
  })

  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [category, setCategory] = useState('general')
  const [audience, setAudience] = useState<FormAudience>('internal')
  const [schema, setSchema] = useState<FormSchema>({ sections: [] })
  const [selectedVersionNo, setSelectedVersionNo] = useState<number | null>(null)
  const [confirmAction, setConfirmAction] = useState<'publish' | 'archive' | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [dragField, setDragField] = useState<{ sIdx: number; fIdx: number } | null>(null)
  const [publicLink, setPublicLink] = useState<PublicLinkResult | null>(null)
  const [showPreview, setShowPreview] = useState(false)

  const handleExportPdf = async () => {
    if (!id) return
    try {
      const blob = await downloadFormPdf(id, selectedVersionNo ?? undefined)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `form-${form?.key ?? id}.pdf`
      a.click()
      URL.revokeObjectURL(url)
    } catch (e) {
      setErrorMsg(errText(e))
    }
  }
  const [notifyEmails, setNotifyEmails] = useState('')

  useEffect(() => {
    const f = formQuery.data
    if (!f) return
    setTitle(f.title)
    setDescription(f.description ?? '')
    setCategory(f.category)
    setAudience(f.audience)
    const emails = f.settings?.notify_emails
    if (Array.isArray(emails)) {
      setNotifyEmails(emails.join(', '))
    }
    const activeVer = f.versions.find((v) => v.version_no === f.current_version_no) ?? f.versions[0]
    if (activeVer) {
      setSchema(structuredClone(activeVer.schema))
      setSelectedVersionNo(activeVer.version_no)
    }
  }, [formQuery.data])

  const invalidate = () => {
    void qc.invalidateQueries({ queryKey: ['form', id] })
    void qc.invalidateQueries({ queryKey: ['forms'] })
  }

  const metaMut = useMutation({
    mutationFn: () =>
      updateForm(id!, {
        title: title.trim(),
        description: description.trim() || null,
        category: category.trim(),
        audience,
        settings: {
          notify_emails: notifyEmails
            .split(',')
            .map((s) => s.trim())
            .filter(Boolean),
        },
      }),
    onSuccess: () => {
      setErrorMsg(null)
      setFeedback('Form metadata saved.')
      invalidate()
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const saveDraftMut = useMutation({
    mutationFn: () => saveDraftVersion(id!, schema),
    onSuccess: (ver) => {
      setErrorMsg(null)
      setFeedback(`Saved draft version v${ver.version_no}.`)
      invalidate()
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const newVersionMut = useMutation({
    mutationFn: () => createNewVersion(id!, schema),
    onSuccess: (ver) => {
      setErrorMsg(null)
      setFeedback(`Created new draft version v${ver.version_no}.`)
      invalidate()
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const publishMut = useMutation({
    mutationFn: () => publishForm(id!, selectedVersionNo ?? undefined),
    onSuccess: (res) => {
      setConfirmAction(null)
      setErrorMsg(null)
      setFeedback(`Published v${res.published_version.version_no} (now immutable).`)
      invalidate()
    },
    onError: (e) => {
      setConfirmAction(null)
      setErrorMsg(errText(e))
    },
  })

  const archiveMut = useMutation({
    mutationFn: () => archiveForm(id!),
    onSuccess: () => {
      setConfirmAction(null)
      setErrorMsg(null)
      setFeedback('Form archived.')
      invalidate()
    },
    onError: (e) => {
      setConfirmAction(null)
      setErrorMsg(errText(e))
    },
  })

  if (formQuery.isPending) return <p className="text-sm text-slate-600">Loading form…</p>
  if (formQuery.isError) {
    return (
      <div
        role="alert"
        className="space-y-2 rounded border border-red-200 bg-red-50 p-4 text-sm text-red-800"
      >
        <p>{errText(formQuery.error)}</p>
        <button
          type="button"
          onClick={() => void formQuery.refetch()}
          className="rounded border border-red-300 bg-white px-3 py-1 font-medium"
        >
          Retry
        </button>
      </div>
    )
  }

  const form = formQuery.data
  if (!form || (!canBuild && !canRead && !canSubmit)) {
    return <p className="text-sm text-slate-600">Form not found.</p>
  }

  const isArchived = form.status === 'archived'
  const readOnly = !canBuild || isArchived
  const allFieldKeys = schema.sections.flatMap((s) => s.fields.map((f) => f.key))
  const fieldTypes: Record<string, FieldType> = Object.fromEntries(
    schema.sections.flatMap((s) => s.fields.map((f) => [f.key, f.type])),
  )

  const updateSection = (sIdx: number, patch: Partial<FormSection>) => {
    setSchema((prev) => ({
      sections: prev.sections.map((sec, i) => (i === sIdx ? { ...sec, ...patch } : sec)),
    }))
  }

  const addSection = () => {
    const n = schema.sections.length + 1
    setSchema((prev) => ({
      sections: [
        ...prev.sections,
        {
          key: `section_${n}`,
          title: `Section ${n}`,
          fields: [
            {
              key: `field_${n}_1`,
              label: `Field ${n}.1`,
              type: 'text',
              required: false,
            },
          ],
        },
      ],
    }))
  }

  const removeSection = (sIdx: number) => {
    setSchema((prev) => ({
      sections: prev.sections.filter((_, i) => i !== sIdx),
    }))
  }

  const moveField = (sIdx: number, fromIdx: number, toIdx: number) => {
    setSchema((prev) => ({
      sections: prev.sections.map((sec, i) => {
        if (i !== sIdx) return sec
        if (toIdx < 0 || toIdx >= sec.fields.length || fromIdx === toIdx) return sec
        const next = [...sec.fields]
        const [moved] = next.splice(fromIdx, 1)
        if (!moved) return sec
        next.splice(toIdx, 0, moved)
        return { ...sec, fields: next }
      }),
    }))
  }

  const addField = (sIdx: number) => {
    const sec = schema.sections[sIdx]
    if (!sec) return
    const count = sec.fields.length + 1
    const newField: FormField = {
      key: `field_${sIdx + 1}_${count}`,
      label: `Field ${count}`,
      type: 'text',
      required: false,
    }
    updateSection(sIdx, { fields: [...sec.fields, newField] })
  }

  const updateField = (sIdx: number, fIdx: number, patch: Partial<FormField>) => {
    const sec = schema.sections[sIdx]
    if (!sec) return
    const fields = sec.fields.map((fld, i) => (i === fIdx ? { ...fld, ...patch } : fld))
    updateSection(sIdx, { fields })
  }

  const removeField = (sIdx: number, fIdx: number) => {
    const sec = schema.sections[sIdx]
    if (!sec) return
    const fields = sec.fields.filter((_, i) => i !== fIdx)
    updateSection(sIdx, { fields })
  }

  const onSaveMeta = (e: FormEvent) => {
    e.preventDefault()
    setFeedback(null)
    metaMut.mutate()
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link to="/forms" className="text-xs text-brand underline">
            ← Back to Forms
          </Link>
          <h1 className="mt-1 text-2xl font-semibold">{form.title}</h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate-600">
            <span className="font-mono">{form.key}</span>
            <span>•</span>
            <span className="rounded bg-slate-100 px-2 py-0.5 font-medium">{form.status}</span>
            <span>•</span>
            <span>v{form.current_version_no}</span>
            <span>•</span>
            <span>{form.audience}</span>
          </div>
        </div>

        {canRead && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setShowPreview(true)}
              className="rounded border bg-white px-3 py-2 text-sm font-medium"
            >
              Preview Form
            </button>
            <button
              type="button"
              onClick={() => void handleExportPdf()}
              className="rounded border bg-white px-3 py-2 text-sm font-medium"
            >
              Export PDF
            </button>
          </div>
        )}
        {canSubmit && form.status === 'published' && (
          <Link
            to={`/forms/${form.id}/submit`}
            className="rounded border border-brand px-3 py-2 text-sm font-medium text-brand"
          >
            Fill Published Form
          </Link>
        )}
        {canBuild && (
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={readOnly || saveDraftMut.isPending}
              onClick={() => {
                setFeedback(null)
                saveDraftMut.mutate()
              }}
              className="rounded border bg-white px-3 py-2 text-sm font-medium disabled:opacity-50"
            >
              Save Draft
            </button>
            <button
              type="button"
              disabled={readOnly || newVersionMut.isPending}
              onClick={() => {
                setFeedback(null)
                newVersionMut.mutate()
              }}
              className="rounded border bg-white px-3 py-2 text-sm font-medium disabled:opacity-50"
            >
              New Version
            </button>
            <button
              type="button"
              disabled={readOnly || publishMut.isPending}
              onClick={() => setConfirmAction('publish')}
              className="rounded bg-brand px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
            >
              Publish
            </button>
            <button
              type="button"
              disabled={readOnly || archiveMut.isPending}
              onClick={() => setConfirmAction('archive')}
              className="rounded border border-red-300 bg-white px-3 py-2 text-sm font-medium text-red-700 disabled:opacity-50"
            >
              Archive
            </button>
          </div>
        )}
      </div>

      {showPreview && (
        <div
          role="dialog"
          aria-label="Form Preview"
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
        >
          <div className="max-h-[85vh] w-full max-w-2xl overflow-y-auto rounded bg-white p-6 shadow-xl">
            <div className="mb-4 flex items-start justify-between gap-4 border-b pb-3">
              <div>
                <h2 className="text-lg font-semibold">{title || form.title}</h2>
                {description && <p className="text-sm text-slate-600">{description}</p>}
              </div>
              <button
                type="button"
                onClick={() => setShowPreview(false)}
                className="rounded border px-3 py-1 text-sm"
              >
                Close
              </button>
            </div>
            {schema.sections.length === 0 ? (
              <p className="text-sm text-slate-500">No sections added yet.</p>
            ) : (
              <div className="space-y-4">
                {schema.sections.map((sec, sIdx) => (
                  <div key={sec.key || sIdx} className="rounded border p-3">
                    <h3 className="mb-2 text-sm font-semibold">
                      {sIdx + 1}. {sec.title || sec.key}
                    </h3>
                    {sec.fields.length === 0 ? (
                      <p className="text-xs text-slate-500">No fields in this section.</p>
                    ) : (
                      <ul className="space-y-1.5 text-sm">
                        {sec.fields.map((fld, fIdx) => (
                          <li key={fld.key || fIdx} className="flex items-center justify-between">
                            <span>
                              {fld.label || fld.key}
                              {fld.required && <span className="ml-1 text-red-600">*</span>}
                            </span>
                            <span className="rounded bg-slate-100 px-2 py-0.5 text-xs text-slate-600">
                              {fld.type}
                            </span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}

      {confirmAction && canBuild && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded border border-amber-300 bg-amber-50 p-4 text-sm"
        >
          <span>
            {confirmAction === 'publish'
              ? `Publish version v${selectedVersionNo ?? form.current_version_no}? Published versions become immutable.`
              : 'Archive this form? Archived forms cannot be edited or published.'}
          </span>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() =>
                confirmAction === 'publish' ? publishMut.mutate() : archiveMut.mutate()
              }
              className="rounded bg-brand px-3 py-1.5 font-medium text-white"
            >
              {confirmAction === 'publish' ? 'Confirm Publish' : 'Confirm Archive'}
            </button>
            <button
              type="button"
              onClick={() => setConfirmAction(null)}
              className="rounded border bg-white px-3 py-1.5"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {feedback && (
        <div
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 p-3 text-sm text-emerald-900"
        >
          {feedback}
        </div>
      )}

      {errorMsg && (
        <div
          role="alert"
          className="rounded border border-red-200 bg-red-50 p-3 text-sm text-red-800"
        >
          {errorMsg}
        </div>
      )}

      <form onSubmit={onSaveMeta} className="space-y-4 rounded border bg-white p-4">
        <h2 className="text-lg font-medium">Form Metadata</h2>
        <div className="grid gap-4 sm:grid-cols-3">
          <div>
            <label htmlFor="meta-title" className="block text-sm font-medium">
              Title
            </label>
            <input
              id="meta-title"
              disabled={readOnly}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              className="mt-1 w-full rounded border px-3 py-2 text-sm disabled:bg-slate-100"
            />
          </div>
          <div>
            <label htmlFor="meta-category" className="block text-sm font-medium">
              Category
            </label>
            <input
              id="meta-category"
              disabled={readOnly}
              value={category}
              onChange={(e) => setCategory(e.target.value)}
              className="mt-1 w-full rounded border px-3 py-2 text-sm disabled:bg-slate-100"
            />
          </div>
          <div>
            <label htmlFor="meta-audience" className="block text-sm font-medium">
              Audience
            </label>
            <select
              id="meta-audience"
              disabled={readOnly}
              value={audience}
              onChange={(e) => setAudience(e.target.value as FormAudience)}
              className="mt-1 w-full rounded border px-3 py-2 text-sm disabled:bg-slate-100"
            >
              <option value="internal">Internal</option>
              <option value="external">External</option>
              <option value="both">Both</option>
            </select>
          </div>
        </div>
        <div>
          <label htmlFor="meta-desc" className="block text-sm font-medium">
            Description
          </label>
          <input
            id="meta-desc"
            disabled={readOnly}
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            className="mt-1 w-full rounded border px-3 py-2 text-sm disabled:bg-slate-100"
          />
        </div>
        {canBuild && !isArchived && (
          <button
            type="submit"
            disabled={metaMut.isPending}
            className="rounded border bg-slate-50 px-3 py-1.5 text-sm font-medium"
          >
            {metaMut.isPending ? 'Saving…' : 'Save Metadata'}
          </button>
        )}
      </form>

      <div className="space-y-4 rounded border bg-white p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-lg font-medium">
            Schema Builder (Editing v{selectedVersionNo ?? form.current_version_no})
          </h2>
          {!readOnly && (
            <button
              type="button"
              onClick={addSection}
              className="rounded border px-3 py-1.5 text-sm font-medium"
            >
              Add Section
            </button>
          )}
        </div>

        {schema.sections.map((sec, sIdx) => (
          <div key={sIdx} className="space-y-4 rounded border border-slate-300 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap gap-3">
                <input
                  aria-label={`Section ${sIdx + 1} key`}
                  disabled={readOnly}
                  value={sec.key}
                  onChange={(e) => updateSection(sIdx, { key: e.target.value })}
                  placeholder="section_key"
                  className="rounded border px-2 py-1 font-mono text-xs disabled:bg-slate-100"
                />
                <input
                  aria-label={`Section ${sIdx + 1} title`}
                  disabled={readOnly}
                  value={sec.title}
                  onChange={(e) => updateSection(sIdx, { title: e.target.value })}
                  placeholder="Section Title"
                  className="rounded border px-2 py-1 text-sm font-medium disabled:bg-slate-100"
                />
              </div>
              {!readOnly && (
                <div className="flex gap-2">
                  <button
                    type="button"
                    onClick={() => addField(sIdx)}
                    className="rounded border px-2 py-1 text-xs"
                  >
                    Add Field
                  </button>
                  <button
                    type="button"
                    onClick={() => removeSection(sIdx)}
                    className="text-xs text-red-700 underline"
                  >
                    Remove Section
                  </button>
                </div>
              )}
            </div>

            <div className="space-y-3">
              {sec.fields.map((fld, fIdx) => {
                const otherFieldKeys = allFieldKeys.filter((k) => k !== fld.key)
                const c = fld.constraints ?? {}
                return (
                  <div
                    key={fIdx}
                    draggable={!readOnly}
                    onDragStart={() => setDragField({ sIdx, fIdx })}
                    onDragOver={(e) => {
                      if (!readOnly) e.preventDefault()
                    }}
                    onDrop={() => {
                      if (dragField && dragField.sIdx === sIdx) {
                        moveField(sIdx, dragField.fIdx, fIdx)
                      }
                      setDragField(null)
                    }}
                    className="space-y-3 rounded border bg-slate-50 p-3"
                  >
                    {!readOnly && (
                      <div className="flex items-center justify-between text-xs text-slate-500">
                        <span className="cursor-grab select-none">⋮⋮ Drag to reorder</span>
                        <div className="flex gap-2">
                          <button
                            type="button"
                            disabled={fIdx === 0}
                            onClick={() => moveField(sIdx, fIdx, fIdx - 1)}
                            className="rounded border bg-white px-2 py-0.5 disabled:opacity-40"
                          >
                            ↑ Up
                          </button>
                          <button
                            type="button"
                            disabled={fIdx >= sec.fields.length - 1}
                            onClick={() => moveField(sIdx, fIdx, fIdx + 1)}
                            className="rounded border bg-white px-2 py-0.5 disabled:opacity-40"
                          >
                            ↓ Down
                          </button>
                        </div>
                      </div>
                    )}
                    <div className="grid gap-3 sm:grid-cols-4">
                      <div>
                        <label className="block text-xs text-slate-600">Field Key</label>
                        <input
                          aria-label={`Field ${sIdx + 1}.${fIdx + 1} key`}
                          disabled={readOnly}
                          value={fld.key}
                          onChange={(e) => updateField(sIdx, fIdx, { key: e.target.value })}
                          className="mt-1 w-full rounded border bg-white px-2 py-1 font-mono text-xs disabled:bg-slate-100"
                        />
                      </div>
                      <div>
                        <label className="block text-xs text-slate-600">Label</label>
                        <input
                          aria-label={`Field ${sIdx + 1}.${fIdx + 1} label`}
                          disabled={readOnly}
                          value={fld.label}
                          onChange={(e) => updateField(sIdx, fIdx, { label: e.target.value })}
                          className="mt-1 w-full rounded border bg-white px-2 py-1 text-xs disabled:bg-slate-100"
                        />
                      </div>
                      <div>
                        <label className="block text-xs text-slate-600">Type</label>
                        <select
                          aria-label={`Field ${sIdx + 1}.${fIdx + 1} type`}
                          disabled={readOnly}
                          value={fld.type}
                          onChange={(e) =>
                            updateField(sIdx, fIdx, { type: e.target.value as FieldType })
                          }
                          className="mt-1 w-full rounded border bg-white px-2 py-1 text-xs disabled:bg-slate-100"
                        >
                          {FIELD_TYPES.map((t) => (
                            <option key={t} value={t}>
                              {t}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div className="flex items-end justify-between gap-2">
                        <label className="flex items-center gap-1.5 text-xs">
                          <input
                            type="checkbox"
                            disabled={readOnly}
                            checked={Boolean(fld.required)}
                            onChange={(e) =>
                              updateField(sIdx, fIdx, { required: e.target.checked })
                            }
                          />
                          Required
                        </label>
                        <label className="flex items-center gap-1 text-xs">
                          <input
                            type="checkbox"
                            disabled={readOnly}
                            checked={Boolean(fld.sensitive)}
                            onChange={(e) =>
                              updateField(sIdx, fIdx, { sensitive: e.target.checked })
                            }
                          />
                          Sensitive (Vault)
                        </label>
                        {!readOnly && (
                          <button
                            type="button"
                            onClick={() => removeField(sIdx, fIdx)}
                            className="text-xs text-red-700 underline"
                          >
                            Remove
                          </button>
                        )}
                      </div>
                    </div>

                    {(fld.type === 'select' ||
                      fld.type === 'multiselect' ||
                      fld.type === 'radio') && (
                      <div>
                        <label className="block text-xs text-slate-600">
                          Options (comma-separated)
                        </label>
                        <input
                          disabled={readOnly}
                          value={(c.options ?? []).join(', ')}
                          onChange={(e) =>
                            updateField(sIdx, fIdx, {
                              constraints: {
                                ...c,
                                options: e.target.value
                                  .split(',')
                                  .map((o) => o.trim())
                                  .filter(Boolean),
                              },
                            })
                          }
                          placeholder="US, IN, UK"
                          className="mt-1 w-full rounded border bg-white px-2 py-1 text-xs disabled:bg-slate-100"
                        />
                      </div>
                    )}

                    {(fld.type === 'text' || fld.type === 'textarea') && (
                      <div className="grid gap-2 sm:grid-cols-3">
                        <input
                          type="number"
                          disabled={readOnly}
                          value={c.min_length ?? ''}
                          onChange={(e) =>
                            updateField(sIdx, fIdx, {
                              constraints: {
                                ...c,
                                min_length: e.target.value ? Number(e.target.value) : null,
                              },
                            })
                          }
                          placeholder="min_length"
                          className="rounded border bg-white px-2 py-1 text-xs"
                        />
                        <input
                          type="number"
                          disabled={readOnly}
                          value={c.max_length ?? ''}
                          onChange={(e) =>
                            updateField(sIdx, fIdx, {
                              constraints: {
                                ...c,
                                max_length: e.target.value ? Number(e.target.value) : null,
                              },
                            })
                          }
                          placeholder="max_length"
                          className="rounded border bg-white px-2 py-1 text-xs"
                        />
                        <input
                          disabled={readOnly}
                          value={c.pattern ?? ''}
                          onChange={(e) =>
                            updateField(sIdx, fIdx, {
                              constraints: { ...c, pattern: e.target.value || null },
                            })
                          }
                          placeholder="regex pattern"
                          className="rounded border bg-white px-2 py-1 font-mono text-xs"
                        />
                      </div>
                    )}

                    {fld.type === 'number' && (
                      <div className="grid gap-2 sm:grid-cols-2">
                        <input
                          type="number"
                          disabled={readOnly}
                          value={c.min_value ?? ''}
                          onChange={(e) =>
                            updateField(sIdx, fIdx, {
                              constraints: {
                                ...c,
                                min_value: e.target.value ? Number(e.target.value) : null,
                              },
                            })
                          }
                          placeholder="min_value"
                          className="rounded border bg-white px-2 py-1 text-xs"
                        />
                        <input
                          type="number"
                          disabled={readOnly}
                          value={c.max_value ?? ''}
                          onChange={(e) =>
                            updateField(sIdx, fIdx, {
                              constraints: {
                                ...c,
                                max_value: e.target.value ? Number(e.target.value) : null,
                              },
                            })
                          }
                          placeholder="max_value"
                          className="rounded border bg-white px-2 py-1 text-xs"
                        />
                      </div>
                    )}

                    <div className="grid gap-3 md:grid-cols-2">
                      <ConditionEditor
                        label="Visible when"
                        value={fld.visible_when}
                        availableFields={otherFieldKeys}
                        fieldTypes={fieldTypes}
                        disabled={readOnly}
                        onChange={(node) => updateField(sIdx, fIdx, { visible_when: node })}
                      />
                      <ConditionEditor
                        label="Required when"
                        value={fld.required_when}
                        availableFields={otherFieldKeys}
                        fieldTypes={fieldTypes}
                        disabled={readOnly}
                        onChange={(node) => updateField(sIdx, fIdx, { required_when: node })}
                      />
                    </div>
                  </div>
                )
              })}
            </div>
          </div>
        ))}
      </div>

      {canBuild && (
        <div className="space-y-3 rounded border bg-white p-4">
          <h2 className="text-lg font-medium">Sharing, QR & Notifications</h2>
          <div>
            <label
              htmlFor="form-notify-emails"
              className="block text-xs font-medium text-slate-600"
            >
              Notification Emails (comma-separated, saved with Metadata)
            </label>
            <input
              id="form-notify-emails"
              disabled={isArchived}
              value={notifyEmails}
              onChange={(e) => setNotifyEmails(e.target.value)}
              placeholder="ops@rooman.net, compliance@rooman.net"
              className="mt-1 w-full rounded border px-3 py-1.5 text-sm"
            />
          </div>
          {form.status === 'published' && (
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => {
                  enablePublicLink(form.id, true)
                    .then((res) => {
                      setPublicLink(res)
                      setFeedback('Public link & QR code enabled.')
                    })
                    .catch((e) => setErrorMsg(errText(e)))
                }}
                className="rounded bg-indigo-600 px-3 py-1.5 text-xs font-medium text-white"
              >
                Enable Public Link & QR
              </button>
              {form.public_enabled && (
                <button
                  type="button"
                  onClick={() => {
                    disablePublicLink(form.id)
                      .then(() => {
                        setPublicLink(null)
                        setFeedback('Public link disabled.')
                        invalidate()
                      })
                      .catch((e) => setErrorMsg(errText(e)))
                  }}
                  className="rounded border border-red-300 px-3 py-1.5 text-xs text-red-700"
                >
                  Disable Public Link
                </button>
              )}
            </div>
          )}
          {publicLink && (
            <div className="grid gap-4 rounded border bg-slate-50 p-3 sm:grid-cols-2">
              <div className="space-y-2 text-xs">
                <div>
                  <strong>Public URL:</strong>{' '}
                  <code className="break-all font-mono">{publicLink.public_url}</code>
                </div>
                <div>
                  <strong>iFrame Embed:</strong>
                  <pre className="mt-1 overflow-x-auto rounded bg-white p-2 text-[11px]">
                    {publicLink.iframe_html}
                  </pre>
                </div>
              </div>
              <div
                className="flex items-center justify-center"
                dangerouslySetInnerHTML={{ __html: publicLink.qr_svg }}
              />
            </div>
          )}
        </div>
      )}

      <div className="space-y-3 rounded border bg-white p-4">
        <h2 className="text-lg font-medium">Versions</h2>
        <div className="space-y-2">
          {form.versions.map((ver) => (
            <div
              key={ver.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded border px-3 py-2 text-sm"
            >
              <div>
                <span className="font-medium">v{ver.version_no}</span>
                <span className="ml-2 rounded bg-slate-100 px-2 py-0.5 text-xs">
                  {ver.immutable ? 'Immutable (Published)' : 'Draft'}
                </span>
                {ver.published_at && (
                  <span className="ml-2 text-xs text-slate-500">Published {ver.published_at}</span>
                )}
              </div>
              <button
                type="button"
                onClick={() => {
                  setSchema(structuredClone(ver.schema))
                  setSelectedVersionNo(ver.version_no)
                }}
                className="text-xs text-brand underline"
              >
                Load v{ver.version_no}
              </button>
            </div>
          ))}
        </div>
      </div>

      {id && <FormOrdersSection formId={id} />}
    </section>
  )
}

interface FormOrderItem {
  id: string
  status: string
  currency: string
  amount_minor: number
  provider: string
  receipt_number?: string | null
  created_at?: string
}

function FormOrdersSection({ formId }: { formId: string }) {
  const qc = useQueryClient()
  const [itemName, setItemName] = useState('Standard Registration Fee')
  const [unitPriceMinor, setUnitPriceMinor] = useState('50000')
  const [currency, setCurrency] = useState('INR')
  const [orderFeedback, setOrderFeedback] = useState<string | null>(null)

  const ordersQ = useQuery({
    queryKey: ['form-orders', formId],
    queryFn: () => apiFetch<{ items: FormOrderItem[] }>(`/api/v1/forms/${formId}/orders`),
  })

  const createOrderMut = useMutation({
    mutationFn: () =>
      postJson<FormOrderItem>(`/api/v1/forms/${formId}/orders`, {
        currency,
        provider: 'mock_local',
        line_items: [
          {
            sku: 'form-fee',
            name: itemName.trim() || 'Form Fee',
            quantity: 1,
            unit_amount_minor: Math.max(100, Number(unitPriceMinor) || 50000),
          },
        ],
      }),
    onSuccess: (ord) => {
      setOrderFeedback(`Created local sandbox order ${ord.id.slice(0, 8)} (${ord.status}).`)
      void qc.invalidateQueries({ queryKey: ['form-orders', formId] })
    },
  })

  const checkoutMut = useMutation({
    mutationFn: (orderId: string) =>
      postJson<FormOrderItem>(`/api/v1/form-orders/${orderId}/checkout`, { outcome: 'paid' }),
    onSuccess: (ord) => {
      setOrderFeedback(`Order ${ord.id.slice(0, 8)} checked out (${ord.status}).`)
      void qc.invalidateQueries({ queryKey: ['form-orders', formId] })
    },
  })

  const reconcileMut = useMutation({
    mutationFn: (orderId: string) =>
      postJson<FormOrderItem>(`/api/v1/form-orders/${orderId}/reconcile`, {}),
    onSuccess: (ord) => {
      setOrderFeedback(`Order ${ord.id.slice(0, 8)} reconciled (${ord.status}).`)
      void qc.invalidateQueries({ queryKey: ['form-orders', formId] })
    },
  })

  const orders = ordersQ.data?.items ?? []

  return (
    <div className="rounded border bg-white p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-medium">Payments &amp; Orders (Local Sandbox)</h2>
          <p className="text-xs text-slate-500">
            Uses internal <code>mock_local</code> adapter in development/test; blocked in
            production.
          </p>
        </div>
      </div>

      {orderFeedback && (
        <p
          role="status"
          className="rounded border border-emerald-200 bg-emerald-50 p-2 text-xs text-emerald-900"
        >
          {orderFeedback}
        </p>
      )}
      {(createOrderMut.isError || checkoutMut.isError || reconcileMut.isError) && (
        <p
          role="alert"
          className="rounded border border-red-200 bg-red-50 p-2 text-xs text-red-800"
        >
          {errText(createOrderMut.error ?? checkoutMut.error ?? reconcileMut.error)}
        </p>
      )}

      <div className="grid gap-2 sm:grid-cols-4 items-end">
        <label className="text-xs">
          Line item
          <input
            className="mt-1 w-full rounded border px-2 py-1 text-sm"
            value={itemName}
            onChange={(e) => setItemName(e.target.value)}
          />
        </label>
        <label className="text-xs">
          Amount (minor units)
          <input
            type="number"
            min={100}
            className="mt-1 w-full rounded border px-2 py-1 text-sm"
            value={unitPriceMinor}
            onChange={(e) => setUnitPriceMinor(e.target.value)}
          />
        </label>
        <label className="text-xs">
          Currency
          <select
            className="mt-1 w-full rounded border px-2 py-1 text-sm"
            value={currency}
            onChange={(e) => setCurrency(e.target.value)}
          >
            <option value="INR">INR</option>
            <option value="USD">USD</option>
            <option value="EUR">EUR</option>
          </select>
        </label>
        <button
          type="button"
          onClick={() => createOrderMut.mutate()}
          disabled={createOrderMut.isPending}
          className="rounded bg-[#1A1C1E] px-3 py-1.5 text-xs font-medium text-white hover:bg-black/80"
        >
          {createOrderMut.isPending ? 'Creating…' : 'Create Test Order'}
        </button>
      </div>

      {orders.length === 0 ? (
        <p className="text-xs text-slate-500">No orders recorded for this form yet.</p>
      ) : (
        <div className="space-y-2 text-xs">
          {orders.map((o) => (
            <div
              key={o.id}
              className="flex flex-wrap items-center justify-between gap-2 rounded border p-2"
            >
              <div>
                <span className="font-mono">{o.id.slice(0, 8)}</span> ·{' '}
                <span className="font-medium">
                  {(o.amount_minor / 100).toFixed(2)} {o.currency}
                </span>{' '}
                · <span className="uppercase">{o.status}</span> · provider:{' '}
                <code>{o.provider}</code>
              </div>
              <div className="flex gap-2">
                {['created', 'pending'].includes(o.status) && (
                  <button
                    type="button"
                    onClick={() => checkoutMut.mutate(o.id)}
                    className="rounded border px-2 py-1 hover:bg-slate-50"
                  >
                    Simulate Paid
                  </button>
                )}
                <button
                  type="button"
                  onClick={() => reconcileMut.mutate(o.id)}
                  className="rounded border px-2 py-1 hover:bg-slate-50"
                >
                  Reconcile
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
