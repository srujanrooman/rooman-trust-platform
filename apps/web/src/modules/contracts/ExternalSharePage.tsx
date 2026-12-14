import { useState, type FormEvent } from 'react'
import { useParams } from 'react-router-dom'
import { ApiError, postJson } from '../../services/api'
import { Alert, Badge, BrandLogo, Button, Card, Input } from '../../shared/theme'

interface SharedView {
  contract_id: string
  title: string
  status: string
  permission: 'view' | 'comment' | 'redline'
  recipient_name: string
  version_no: number
  body_text: string
  comments: {
    id: string
    body: string
    is_external: boolean
    author_label: string
    created_at: string
  }[]
  redlines: {
    id: string
    section_label: string
    original_text: string
    proposed_text: string
    status: string
    external_author_label?: string | null
  }[]
}

export function ExternalSharePage() {
  const { token = '' } = useParams()
  const [password, setPassword] = useState('')
  const [data, setData] = useState<SharedView | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [commentBody, setCommentBody] = useState('')
  const [redline, setRedline] = useState({
    section_label: 'Body',
    original_text: '',
    proposed_text: '',
    rationale: '',
  })
  const [notice, setNotice] = useState<string | null>(null)

  async function loadShare(e?: FormEvent) {
    e?.preventDefault()
    setErr(null)
    try {
      const res = await postJson<SharedView>(`/api/v1/contract-shares/${token}/access`, {
        password: password || null,
      })
      setData(res)
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.message : 'Unable to access shared contract')
    }
  }

  async function submitComment(e: FormEvent) {
    e.preventDefault()
    if (!commentBody.trim()) return
    setErr(null)
    try {
      await postJson(`/api/v1/contract-shares/${token}/comments`, {
        body: commentBody,
        password: password || null,
      })
      setCommentBody('')
      setNotice('Comment submitted.')
      await loadShare()
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.message : 'Failed to post comment')
    }
  }

  async function submitRedline(e: FormEvent) {
    e.preventDefault()
    if (!redline.proposed_text.trim()) return
    setErr(null)
    try {
      await postJson(`/api/v1/contract-shares/${token}/redlines`, {
        ...redline,
        password: password || null,
      })
      setRedline({ section_label: 'Body', original_text: '', proposed_text: '', rationale: '' })
      setNotice('Proposed redline submitted.')
      await loadShare()
    } catch (ex) {
      setErr(ex instanceof ApiError ? ex.message : 'Failed to submit redline')
    }
  }

  return (
    <div className="min-h-screen bg-[var(--color-surface)] p-6 text-[var(--color-ink)]">
      <div className="mx-auto max-w-4xl space-y-4">
        <div className="flex items-center justify-between">
          <BrandLogo variant="dark" />
          <Badge tone="info">External Contract Review</Badge>
        </div>

        {err && <Alert tone="danger">{err}</Alert>}
        {notice && <Alert tone="success">{notice}</Alert>}

        {!data ? (
          <Card title="Access Shared Contract">
            <form onSubmit={(e) => void loadShare(e)} className="space-y-3">
              <p className="text-sm text-[var(--color-ink-muted)]">
                Enter the share password if required by the sender, then open the contract.
              </p>
              <Input
                label="Share password (optional)"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
              <Button type="submit">Open Contract</Button>
            </form>
          </Card>
        ) : (
          <>
            <Card title={`${data.title} (v${data.version_no})`}>
              <div className="mb-3 flex flex-wrap gap-2">
                <Badge tone="neutral">{data.status}</Badge>
                <Badge tone="info">Permission: {data.permission}</Badge>
                <span className="text-xs text-[var(--color-ink-muted)]">
                  Shared with {data.recipient_name}
                </span>
              </div>
              <pre className="max-h-96 overflow-auto whitespace-pre-wrap rounded bg-slate-50 p-3 text-sm">
                {data.body_text}
              </pre>
            </Card>

            {(data.permission === 'comment' || data.permission === 'redline') && (
              <Card title="Negotiation Comments">
                <ul className="mb-3 space-y-2 text-sm">
                  {data.comments.map((cm) => (
                    <li key={cm.id} className="rounded border border-[var(--color-border)] p-2">
                      <span className="font-medium">{cm.author_label}:</span> {cm.body}
                    </li>
                  ))}
                </ul>
                <form onSubmit={(e) => void submitComment(e)} className="flex gap-2">
                  <input
                    aria-label="External comment"
                    className="flex-1 rounded border border-[var(--color-border-strong)] px-3 py-1.5 text-sm"
                    placeholder="Add review comment..."
                    value={commentBody}
                    onChange={(e) => setCommentBody(e.target.value)}
                  />
                  <Button type="submit">Send Comment</Button>
                </form>
              </Card>
            )}

            {data.permission === 'redline' && (
              <Card title="Proposed Redlines">
                <ul className="mb-3 space-y-2 text-sm">
                  {data.redlines.map((r) => (
                    <li key={r.id} className="rounded border border-[var(--color-border)] p-2">
                      <div className="flex items-center justify-between">
                        <span className="font-medium">{r.section_label}</span>
                        <Badge
                          tone={
                            r.status === 'accepted'
                              ? 'success'
                              : r.status === 'rejected'
                                ? 'danger'
                                : 'warning'
                          }
                        >
                          {r.status}
                        </Badge>
                      </div>
                      <p className="text-xs text-rose-700 line-through">{r.original_text}</p>
                      <p className="text-xs text-emerald-800">{r.proposed_text}</p>
                    </li>
                  ))}
                </ul>
                <form onSubmit={(e) => void submitRedline(e)} className="grid gap-2">
                  <Input
                    label="Section"
                    value={redline.section_label}
                    onChange={(e) => setRedline((s) => ({ ...s, section_label: e.target.value }))}
                  />
                  <Input
                    label="Original text to replace"
                    value={redline.original_text}
                    onChange={(e) => setRedline((s) => ({ ...s, original_text: e.target.value }))}
                  />
                  <Input
                    label="Proposed replacement text"
                    required
                    value={redline.proposed_text}
                    onChange={(e) => setRedline((s) => ({ ...s, proposed_text: e.target.value }))}
                  />
                  <Button type="submit">Submit Redline</Button>
                </form>
              </Card>
            )}
          </>
        )}
      </div>
    </div>
  )
}
