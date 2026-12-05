import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { ApiError } from '../../services/api'
import { useAuth } from '../../services/auth'
import { AttachmentPanel } from './AttachmentPanel'
import {
  createSubmission,
  getForm,
  getSubmission,
  listAttachments,
  submitSubmission,
  updateSubmissionDraft,
  uploadAttachment,
} from './api'
import { evaluateCondition, validateClientAnswers } from './conditions'
import type { FormField } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

export function FormSubmitPage() {
  const { id } = useParams<{ id: string }>()
  const [searchParams, setSearchParams] = useSearchParams()
  const submissionId = searchParams.get('submissionId')
  const navigate = useNavigate()
  const qc = useQueryClient()
  const { can } = useAuth()

  const canSubmit = can('form.submit')
  const canRetryScan = can('form.submit') || can('form.review')

  const formQuery = useQuery({
    queryKey: ['form', id],
    queryFn: () => getForm(id!),
    enabled: Boolean(id) && canSubmit,
  })

  const subQuery = useQuery({
    queryKey: ['form-submission', submissionId],
    queryFn: () => getSubmission(submissionId!),
    enabled: Boolean(submissionId) && canSubmit,
  })

  const attQuery = useQuery({
    queryKey: ['form-submission-attachments', submissionId],
    queryFn: () => listAttachments(submissionId!),
    enabled: Boolean(submissionId) && canSubmit,
  })

  const [answers, setAnswers] = useState<Record<string, unknown>>({})
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({})
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [feedback, setFeedback] = useState<string | null>(null)
  const [uploadingField, setUploadingField] = useState<string | null>(null)

  useEffect(() => {
    if (subQuery.data) {
      setAnswers({ ...subQuery.data.answers })
    }
  }, [subQuery.data])

  const ensureDraftSubmission = async (): Promise<string> => {
    if (submissionId) return submissionId
    const created = await createSubmission(id!, { answers })
    setSearchParams({ submissionId: created.id }, { replace: true })
    void qc.invalidateQueries({ queryKey: ['form-submissions'] })
    return created.id
  }

  const saveDraftMut = useMutation({
    mutationFn: async () => {
      if (submissionId) {
        return updateSubmissionDraft(submissionId, answers)
      }
      const created = await createSubmission(id!, { answers })
      setSearchParams({ submissionId: created.id }, { replace: true })
      return created
    },
    onSuccess: (sub) => {
      setErrorMsg(null)
      setFieldErrors({})
      setFeedback(`Saved draft submission (${sub.status}).`)
      void qc.invalidateQueries({ queryKey: ['form-submission', sub.id] })
      void qc.invalidateQueries({ queryKey: ['form-submissions'] })
    },
    onError: (e) => {
      if (e instanceof ApiError && e.errors && e.errors.length > 0) {
        setFieldErrors(Object.fromEntries(e.errors.map((item) => [item.field, item.message])))
      }
      setErrorMsg(errText(e))
    },
  })

  const submitMut = useMutation({
    mutationFn: async () => {
      const sid = await ensureDraftSubmission()
      return submitSubmission(sid, answers)
    },
    onSuccess: (sub) => {
      setErrorMsg(null)
      setFieldErrors({})
      void qc.invalidateQueries({ queryKey: ['form-submission', sub.id] })
      void qc.invalidateQueries({ queryKey: ['form-submissions'] })
      navigate(`/form-submissions/${sub.id}`)
    },
    onError: (e) => {
      if (e instanceof ApiError && e.errors && e.errors.length > 0) {
        setFieldErrors(Object.fromEntries(e.errors.map((item) => [item.field, item.message])))
      }
      setErrorMsg(errText(e))
    },
  })

  const handleUpload = async (fieldKey: string, file: File | undefined) => {
    if (!file) return
    setErrorMsg(null)
    setFeedback(null)
    setUploadingField(fieldKey)
    try {
      const sid = await ensureDraftSubmission()
      const att = await uploadAttachment(sid, fieldKey, file)
      void qc.invalidateQueries({ queryKey: ['form-submission-attachments', sid] })
      setFeedback(`Uploaded "${att.filename}" (${att.status}).`)
    } catch (e) {
      setErrorMsg(errText(e))
    } finally {
      setUploadingField(null)
    }
  }

  if (!canSubmit) {
    return (
      <section>
        <h1 className="mb-2 text-2xl font-semibold">Submit Form</h1>
        <p role="alert" className="text-red-700">
          You do not have permission to submit forms.
        </p>
      </section>
    )
  }

  if (formQuery.isPending || (submissionId && subQuery.isPending)) {
    return <p className="text-sm text-slate-600">Loading form…</p>
  }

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
          className="rounded border bg-white px-3 py-1 font-medium"
        >
          Retry
        </button>
      </div>
    )
  }

  if (subQuery.isError) {
    return (
      <div
        role="alert"
        className="rounded border border-red-200 bg-red-50 p-4 text-sm text-red-800"
      >
        {errText(subQuery.error)}
      </div>
    )
  }

  const form = formQuery.data
  if (!form) return <p className="text-sm text-slate-600">Form not found.</p>

  const existingSub = subQuery.data
  // Always pin rendering to the existing submission's exact form_version_id; never switch versions silently.
  const targetVersionId = existingSub ? existingSub.form_version_id : form.current_version_id
  const pinnedVersion = form.versions.find((v) => v.id === targetVersionId && v.immutable)

  if (!pinnedVersion) {
    return (
      <section className="space-y-2">
        <Link to="/forms" className="text-xs text-brand underline">
          ← Back to Forms
        </Link>
        <h1 className="text-2xl font-semibold">{form.title}</h1>
        <p role="alert" className="text-sm text-red-700">
          No published immutable version is available for submission.
        </p>
      </section>
    )
  }

  const attachments = attQuery.data?.items ?? []
  const releasedFileFields = new Set(
    attachments.filter((a) => a.status === 'released').map((a) => a.field_key),
  )

  const isEditable =
    !existingSub || existingSub.status === 'draft' || existingSub.status === 'returned_for_changes'

  const setVal = (key: string, val: unknown) => {
    setAnswers((prev) => ({ ...prev, [key]: val }))
    setFieldErrors((prev) => {
      if (!(key in prev)) return prev
      const next = { ...prev }
      delete next[key]
      return next
    })
  }

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    setFeedback(null)
    const clientErrs = validateClientAnswers(pinnedVersion.schema, answers, releasedFileFields)
    if (Object.keys(clientErrs).length > 0) {
      setFieldErrors(clientErrs)
      setErrorMsg('Please fix the highlighted fields before submitting.')
      return
    }
    setFieldErrors({})
    submitMut.mutate()
  }

  const renderFieldInput = (fld: FormField, required: boolean) => {
    const val = answers[fld.key]
    const c = fld.constraints ?? {}
    const inputId = `field-${fld.key}`

    if (fld.type === 'textarea') {
      return (
        <textarea
          id={inputId}
          disabled={!isEditable}
          required={required}
          rows={3}
          value={typeof val === 'string' ? val : ''}
          onChange={(e) => setVal(fld.key, e.target.value)}
          className="mt-1 w-full rounded border px-3 py-2 text-sm disabled:bg-slate-100"
        />
      )
    }

    if (fld.type === 'boolean') {
      return (
        <label className="mt-1 flex items-center gap-2 text-sm">
          <input
            id={inputId}
            type="checkbox"
            disabled={!isEditable}
            checked={val === true}
            onChange={(e) => setVal(fld.key, e.target.checked)}
          />
          <span>Yes</span>
        </label>
      )
    }

    if (fld.type === 'select') {
      return (
        <select
          id={inputId}
          disabled={!isEditable}
          required={required}
          value={typeof val === 'string' ? val : ''}
          onChange={(e) => setVal(fld.key, e.target.value)}
          className="mt-1 w-full rounded border px-3 py-2 text-sm disabled:bg-slate-100"
        >
          <option value="">Select…</option>
          {(c.options ?? []).map((opt) => (
            <option key={opt} value={opt}>
              {opt}
            </option>
          ))}
        </select>
      )
    }

    if (fld.type === 'multiselect') {
      const selected = Array.isArray(val) ? val.map(String) : []
      return (
        <div className="mt-1 flex flex-wrap gap-3">
          {(c.options ?? []).map((opt) => (
            <label key={opt} className="flex items-center gap-1.5 text-sm">
              <input
                type="checkbox"
                disabled={!isEditable}
                checked={selected.includes(opt)}
                onChange={(e) => {
                  const next = e.target.checked
                    ? [...selected, opt]
                    : selected.filter((item) => item !== opt)
                  setVal(fld.key, next)
                }}
              />
              <span>{opt}</span>
            </label>
          ))}
        </div>
      )
    }

    if (fld.type === 'file') {
      const fieldAttachments = attachments.filter((a) => a.field_key === fld.key)
      return (
        <div className="mt-1 space-y-2">
          {isEditable && (
            <div className="flex flex-wrap items-center gap-2">
              <input
                id={inputId}
                type="file"
                disabled={uploadingField === fld.key}
                onChange={(e) => void handleUpload(fld.key, e.target.files?.[0])}
                className="text-sm"
              />
              {uploadingField === fld.key && (
                <span className="text-xs text-slate-600">Uploading & scanning…</span>
              )}
            </div>
          )}
          <AttachmentPanel
            attachments={fieldAttachments}
            canRetry={canRetryScan}
            onUpdated={() =>
              void qc.invalidateQueries({ queryKey: ['form-submission-attachments', submissionId] })
            }
          />
        </div>
      )
    }

    if (fld.type === 'number') {
      return (
        <input
          id={inputId}
          type="number"
          disabled={!isEditable}
          required={required}
          value={typeof val === 'number' ? String(val) : ''}
          onChange={(e) =>
            setVal(fld.key, e.target.value === '' ? undefined : Number(e.target.value))
          }
          className="mt-1 w-full rounded border px-3 py-2 text-sm disabled:bg-slate-100"
        />
      )
    }

    return (
      <input
        id={inputId}
        type={fld.type === 'email' ? 'email' : fld.type === 'date' ? 'date' : 'text'}
        disabled={!isEditable}
        required={required}
        value={typeof val === 'string' ? val : ''}
        onChange={(e) => setVal(fld.key, e.target.value)}
        className="mt-1 w-full rounded border px-3 py-2 text-sm disabled:bg-slate-100"
      />
    )
  }

  return (
    <section className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <Link to="/forms" className="text-xs text-brand underline">
            ← Back to Forms
          </Link>
          <h1 className="mt-1 text-2xl font-semibold">{form.title}</h1>
          <p className="text-xs text-slate-600">
            Published version v{pinnedVersion.version_no}
            {existingSub && ` • Submission status: ${existingSub.status}`}
          </p>
        </div>
        {existingSub && (
          <Link to={`/form-submissions/${existingSub.id}`} className="text-sm text-brand underline">
            View Submission Detail
          </Link>
        )}
      </div>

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

      <form onSubmit={onSubmit} noValidate className="space-y-6">
        {pinnedVersion.schema.sections.map((sec) => (
          <div key={sec.key} className="space-y-4 rounded border bg-white p-4">
            <h2 className="text-lg font-medium">{sec.title}</h2>
            {sec.fields.map((fld) => {
              const visible = fld.visible_when ? evaluateCondition(fld.visible_when, answers) : true
              if (!visible) return null
              const required =
                Boolean(fld.required) ||
                (fld.required_when ? evaluateCondition(fld.required_when, answers) : false)
              return (
                <div key={fld.key}>
                  <label htmlFor={`field-${fld.key}`} className="block text-sm font-medium">
                    {fld.label}
                    {required && <span className="ml-1 text-red-600">*</span>}
                  </label>
                  {fld.help_text && <p className="text-xs text-slate-500">{fld.help_text}</p>}
                  {renderFieldInput(fld, required)}
                  {fieldErrors[fld.key] && (
                    <p role="alert" className="mt-1 text-xs text-red-700">
                      {fieldErrors[fld.key]}
                    </p>
                  )}
                </div>
              )
            })}
          </div>
        ))}

        {isEditable && (
          <div className="flex flex-wrap gap-3">
            <button
              type="button"
              disabled={saveDraftMut.isPending}
              onClick={() => {
                setFeedback(null)
                saveDraftMut.mutate()
              }}
              className="rounded border bg-white px-4 py-2 text-sm font-medium disabled:opacity-50"
            >
              {saveDraftMut.isPending ? 'Saving…' : 'Save Draft'}
            </button>
            <button
              type="submit"
              disabled={submitMut.isPending}
              className="rounded bg-brand px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
            >
              {submitMut.isPending ? 'Submitting…' : 'Submit Form'}
            </button>
          </div>
        )}
      </form>
    </section>
  )
}
