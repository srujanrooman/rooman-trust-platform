import { useEffect, useMemo, useState, type FormEvent } from 'react'
import { useParams } from 'react-router-dom'
import { getPublicForm, submitPublicForm } from './api'
import { evaluateCondition } from './conditions'
import {
  clearLocalDraft,
  loadLocalDraft,
  newClientSubmissionId,
  queueOfflineSubmission,
  saveLocalDraft,
} from './offline'
import type { FormField, PublicFormView, QuizResultSummary } from './types'

export function PublicFormPage() {
  const { token } = useParams<{ token: string }>()
  const [form, setForm] = useState<PublicFormView | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [answers, setAnswers] = useState<Record<string, unknown>>({})
  const [respondentEmail, setRespondentEmail] = useState('')
  const [pageIdx, setPageIdx] = useState(0)
  const [submitting, setSubmitting] = useState(false)
  const [submittedMsg, setSubmittedMsg] = useState<string | null>(null)
  const [quizResult, setQuizResult] = useState<QuizResultSummary | null>(null)
  const [language, setLanguage] = useState('en')
  const [startedAt] = useState(() => new Date().toISOString())
  const [remainingSec, setRemainingSec] = useState<number | null>(null)
  const [clientSubId, setClientSubId] = useState(() => newClientSubmissionId())
  const [offlineNotice, setOfflineNotice] = useState<string | null>(null)

  useEffect(() => {
    if (!token) return
    setLoading(true)
    getPublicForm(token)
      .then((data) => {
        setForm(data)
        const defaults: Record<string, unknown> = {}
        for (const sec of data.schema.sections) {
          for (const fld of sec.fields) {
            if (fld.default_value !== undefined) {
              defaults[fld.key] = fld.default_value
            }
          }
        }
        const saved = token ? loadLocalDraft(`public:${token}`) : null
        if (saved) {
          setAnswers({ ...defaults, ...(data.prefill ?? {}), ...saved.answers })
          setClientSubId(saved.clientSubmissionId)
        } else {
          setAnswers({ ...defaults, ...(data.prefill ?? {}) })
        }
        if (data.i18n?.default_language) setLanguage(data.i18n.default_language)
        if (data.timer?.enabled && data.timer.time_limit_minutes) {
          setRemainingSec(data.timer.time_limit_minutes * 60)
        }
      })
      .catch((e: unknown) => setError(e instanceof Error ? e.message : 'Unable to load form'))
      .finally(() => setLoading(false))
  }, [token])

  const pages = useMemo(() => {
    if (!form) return []
    const buckets: FormField[][] = [[]]
    for (const sec of form.schema.sections) {
      for (const fld of sec.fields) {
        const currentBucket = buckets[buckets.length - 1]
        if (fld.type === 'page_break') {
          if (currentBucket && currentBucket.length > 0) buckets.push([])
        } else if (currentBucket) {
          currentBucket.push(fld)
        }
      }
    }
    return buckets.filter((b) => b.length > 0)
  }, [form])

  useEffect(() => {
    if (!token || !form || submittedMsg) return
    saveLocalDraft(`public:${token}`, answers, null, clientSubId)
  }, [answers, clientSubId, form, submittedMsg, token])

  useEffect(() => {
    if (remainingSec === null || remainingSec <= 0 || submittedMsg) return
    const t = window.setInterval(() => {
      setRemainingSec((s) => (s !== null && s > 0 ? s - 1 : 0))
    }, 1000)
    return () => window.clearInterval(t)
  }, [remainingSec, submittedMsg])

  async function onSubmit(e: FormEvent) {
    e.preventDefault()
    if (!token || !form) return
    if (typeof navigator !== 'undefined' && navigator.onLine === false) {
      queueOfflineSubmission({
        formId: form.form_id,
        publicToken: token,
        answers,
        clientSubmissionId: clientSubId,
      })
      setOfflineNotice(
        'Offline mode: submission queued locally with duplicate protection. File attachments require connectivity and cannot be queued offline.',
      )
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const res = await submitPublicForm(token, {
        answers,
        respondent_email: respondentEmail.trim() || undefined,
        client_submission_id: clientSubId,
        started_at: startedAt,
      })
      clearLocalDraft(`public:${token}`)
      setQuizResult(res.quiz_result ?? null)
      setSubmittedMsg(res.thank_you_message)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Submission failed')
    } finally {
      setSubmitting(false)
    }
  }

  if (loading) {
    return <div className="p-8 text-center text-sm text-slate-600">Loading form...</div>
  }
  if (!form) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
        <div className="max-w-md w-full bg-white border rounded-xl p-6 text-sm text-red-700">
          {error || 'Form unavailable'}
        </div>
      </div>
    )
  }

  if (submittedMsg) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
        <div className="max-w-lg w-full bg-white border rounded-xl p-6 space-y-3">
          <h1 className="text-xl font-semibold text-slate-900">{form.title}</h1>
          <p className="text-sm text-emerald-800 bg-emerald-50 border border-emerald-200 rounded p-3">
            {submittedMsg}
          </p>
          {quizResult && quizResult.percentage !== undefined && (
            <div className="rounded border border-slate-200 bg-slate-50 p-3 text-sm">
              <p className="font-semibold text-slate-900">
                Quiz Score: {quizResult.score} / {quizResult.max_score} ({quizResult.percentage}%) —{' '}
                {quizResult.passed ? 'Passed' : 'Did not pass'}
              </p>
            </div>
          )}
        </div>
      </div>
    )
  }

  const currentFields = pages[pageIdx] ?? []
  const isLastPage = pageIdx >= pages.length - 1
  const supportedLangs = form.i18n?.supported_languages ?? []
  const isRtl = (form.i18n?.rtl_languages ?? []).includes(language)
  const langTr = form.i18n?.translations?.[language]
  const displayTitle = langTr?.title || form.title
  const displayDesc = langTr?.description || form.description

  return (
    <div dir={isRtl ? 'rtl' : 'ltr'} className="min-h-screen bg-slate-50 py-10 px-4">
      <div className="max-w-2xl mx-auto bg-white border border-slate-200 rounded-2xl shadow-sm p-6 space-y-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <h1 className="text-2xl font-semibold text-slate-900">{displayTitle}</h1>
            {displayDesc && <p className="mt-1 text-sm text-slate-600">{displayDesc}</p>}
            {pages.length > 1 && (
              <div className="mt-2 text-xs text-slate-500">
                Page {pageIdx + 1} of {pages.length}
              </div>
            )}
          </div>
          <div className="flex items-center gap-2">
            {remainingSec !== null && (
              <span className="rounded bg-amber-50 px-2.5 py-1 text-xs font-semibold text-amber-800">
                Time left: {Math.floor(remainingSec / 60)}:
                {String(remainingSec % 60).padStart(2, '0')}
              </span>
            )}
            {supportedLangs.length > 1 && (
              <select
                aria-label="Form language"
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
                className="rounded border border-slate-300 px-2 py-1 text-xs"
              >
                {supportedLangs.map((lang) => (
                  <option key={lang} value={lang}>
                    {lang.toUpperCase()}
                  </option>
                ))}
              </select>
            )}
          </div>
        </div>

        {offlineNotice && (
          <div
            role="status"
            className="rounded bg-amber-50 border border-amber-200 p-3 text-xs text-amber-900"
          >
            {offlineNotice}
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="rounded bg-red-50 border border-red-200 p-3 text-sm text-red-700"
          >
            {error}
          </div>
        )}

        <form onSubmit={onSubmit} className="space-y-4">
          {pageIdx === 0 && (
            <div>
              <label className="block text-sm font-medium text-slate-700">
                Your Email (optional, for confirmation)
              </label>
              <input
                type="email"
                value={respondentEmail}
                onChange={(e) => setRespondentEmail(e.target.value)}
                placeholder="you@example.com"
                className="mt-1 w-full rounded border px-3 py-2 text-sm"
              />
            </div>
          )}

          {currentFields.map((fld) => {
            if (fld.visible_when && !evaluateCondition(fld.visible_when, answers)) return null
            if (fld.type === 'heading') {
              return (
                <h3 key={fld.key} className="text-base font-semibold text-slate-800 pt-2">
                  {fld.label}
                </h3>
              )
            }
            if (fld.type === 'divider') {
              return <hr key={fld.key} className="border-slate-200" />
            }
            const req =
              Boolean(fld.required) ||
              (fld.required_when ? evaluateCondition(fld.required_when, answers) : false)
            const val = answers[fld.key]
            return (
              <div key={fld.key} className="space-y-1">
                <label className="block text-sm font-medium text-slate-800">
                  {fld.label} {req && <span className="text-red-600">*</span>}
                </label>
                {fld.help_text && <p className="text-xs text-slate-500">{fld.help_text}</p>}
                {fld.type === 'textarea' ? (
                  <textarea
                    value={typeof val === 'string' ? val : ''}
                    onChange={(e) => setAnswers((p) => ({ ...p, [fld.key]: e.target.value }))}
                    className="w-full rounded border px-3 py-2 text-sm"
                    rows={3}
                  />
                ) : fld.type === 'boolean' ? (
                  <input
                    type="checkbox"
                    checked={Boolean(val)}
                    onChange={(e) => setAnswers((p) => ({ ...p, [fld.key]: e.target.checked }))}
                  />
                ) : fld.type === 'select' || fld.type === 'radio' ? (
                  <select
                    value={typeof val === 'string' ? val : ''}
                    onChange={(e) => setAnswers((p) => ({ ...p, [fld.key]: e.target.value }))}
                    className="w-full rounded border px-3 py-2 text-sm"
                  >
                    <option value="">Select...</option>
                    {(fld.constraints?.options ?? []).map((o) => (
                      <option key={o} value={o}>
                        {o}
                      </option>
                    ))}
                  </select>
                ) : (
                  <input
                    type={
                      fld.type === 'number' || fld.type === 'rating'
                        ? 'number'
                        : fld.type === 'date'
                          ? 'date'
                          : fld.type === 'time'
                            ? 'time'
                            : fld.type === 'email'
                              ? 'email'
                              : 'text'
                    }
                    value={val !== undefined && val !== null ? String(val) : ''}
                    onChange={(e) =>
                      setAnswers((p) => ({
                        ...p,
                        [fld.key]:
                          fld.type === 'number' || fld.type === 'rating'
                            ? e.target.value === ''
                              ? ''
                              : Number(e.target.value)
                            : e.target.value,
                      }))
                    }
                    placeholder={fld.placeholder ?? undefined}
                    className="w-full rounded border px-3 py-2 text-sm"
                  />
                )}
              </div>
            )
          })}

          <div className="flex items-center justify-between pt-4">
            {pageIdx > 0 ? (
              <button
                type="button"
                onClick={() => setPageIdx((i) => Math.max(0, i - 1))}
                className="rounded border px-4 py-2 text-sm"
              >
                Previous
              </button>
            ) : (
              <span />
            )}
            {!isLastPage ? (
              <button
                type="button"
                onClick={() => setPageIdx((i) => i + 1)}
                className="rounded bg-indigo-600 px-4 py-2 text-sm font-medium text-white"
              >
                Next
              </button>
            ) : (
              <button
                type="submit"
                disabled={submitting}
                className="rounded bg-indigo-600 px-4 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                {submitting ? 'Submitting...' : 'Submit'}
              </button>
            )}
          </div>
        </form>
      </div>
    </div>
  )
}
