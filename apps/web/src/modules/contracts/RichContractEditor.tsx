import { useEffect, useRef, useState } from 'react'
import { API_BASE_URL, ApiError, getAccessToken } from '../../services/api'
import { Alert, Badge, Button, Card } from '../../shared/theme'

/** Escape plain contract text for the editor: no markup is ever interpreted, newlines stay visible. */
function plainTextToHtml(text: string): string {
  return text
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/\r?\n/g, '<br>')
}

export function RichContractEditor({
  contractId,
  initialText,
  onSaved,
}: {
  contractId: string
  initialText: string
  onSaved: () => void
}) {
  const editorRef = useRef<HTMLDivElement>(null)
  const [statusMsg, setStatusMsg] = useState<string | null>(null)
  const [err, setErr] = useState<string | null>(null)
  const [activeCount, setActiveCount] = useState(1)
  const wsRef = useRef<WebSocket | null>(null)
  const expectedShaRef = useRef<string | null>(null)
  const syncTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)
  const [readOnly, setReadOnly] = useState(false)

  useEffect(() => {
    if (editorRef.current && !editorRef.current.innerHTML && initialText) {
      editorRef.current.innerHTML = plainTextToHtml(initialText)
    }
  }, [initialText])

  useEffect(() => {
    const token = getAccessToken()
    if (!token || typeof WebSocket === 'undefined') return
    const wsBase = API_BASE_URL.replace(/^http/i, 'ws')
    const url = `${wsBase || `${location.protocol === 'https:' ? 'wss:' : 'ws:'}//${location.host}`}/api/v1/contracts/${contractId}/collab?token=${encodeURIComponent(token)}`
    try {
      const ws = new WebSocket(url)
      wsRef.current = ws
      ws.onmessage = (ev) => {
        try {
          const msg = JSON.parse(String(ev.data)) as {
            type?: string
            code?: string
            active_users?: string[]
            rich_html?: string
            body_text?: string
          }
          if (msg.type === 'presence' && Array.isArray(msg.active_users)) {
            setActiveCount(Math.max(1, msg.active_users.length))
          } else if (msg.type === 'error') {
            if (msg.code === 'contract_not_editable') {
              setStatusMsg('Live sync paused: this contract is no longer editable.')
            }
          } else if (msg.type === 'draft_sync' && editorRef.current && msg.rich_html) {
            if (document.activeElement !== editorRef.current) {
              editorRef.current.innerHTML = msg.rich_html
              setStatusMsg('Synced live collaborator edit.')
            }
          }
        } catch {
          // ignore malformed WS frames
        }
      }
      ws.onclose = (ev) => {
        // 4403: the server refused live editing (no edit permission / session revoked).
        if (ev.code === 4403) {
          setReadOnly(true)
          setStatusMsg('Live co-authoring is unavailable: you do not have edit access.')
        } else if (ev.code === 4401) {
          setErr('Your session has ended. Sign in again to continue live editing.')
        }
      }
      return () => {
        ws.onclose = null
        if (syncTimerRef.current) clearTimeout(syncTimerRef.current)
        ws.close()
        wsRef.current = null
      }
    } catch {
      return undefined
    }
  }, [contractId])

  function exec(cmd: string, value?: string) {
    editorRef.current?.focus()
    document.execCommand(cmd, false, value)
  }

  function sendSync() {
    const el = editorRef.current
    if (!el || readOnly || wsRef.current?.readyState !== WebSocket.OPEN) return
    wsRef.current.send(
      JSON.stringify({
        type: 'draft_sync',
        body_text: el.innerText,
        rich_html: el.innerHTML,
      }),
    )
  }

  // Debounced: typing must not send one frame (and one server authorization) per keystroke.
  function broadcastSync() {
    if (syncTimerRef.current) clearTimeout(syncTimerRef.current)
    syncTimerRef.current = setTimeout(sendSync, 300)
  }

  async function autosave() {
    const el = editorRef.current
    if (!el) return
    setErr(null)
    setStatusMsg(null)
    const token = getAccessToken()
    try {
      const res = await fetch(`${API_BASE_URL}/api/v1/contracts/${contractId}/autosave`, {
        method: 'PUT',
        credentials: 'include',
        headers: {
          'Content-Type': 'application/json',
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
        },
        body: JSON.stringify({
          body_text: el.innerText,
          rich_html: el.innerHTML,
          ...(expectedShaRef.current ? { expected_content_sha256: expectedShaRef.current } : {}),
        }),
      })
      if (!res.ok)
        throw new ApiError(
          res.status,
          res.status === 409
            ? 'Concurrent edit conflict: refresh before saving'
            : 'Autosave failed',
        )
      const data = (await res.json()) as { content_sha256?: string }
      if (data.content_sha256) expectedShaRef.current = data.content_sha256
      setStatusMsg('Draft autosaved.')
      broadcastSync()
      onSaved()
    } catch (e) {
      setErr(e instanceof ApiError ? e.message : 'Autosave failed')
    }
  }

  return (
    <Card title="Rich-Text Document Editor & Co-Authoring">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div
          className="flex flex-wrap gap-1"
          role="toolbar"
          aria-label="Document formatting toolbar"
        >
          <Button size="sm" variant="secondary" type="button" onClick={() => exec('bold')}>
            Bold
          </Button>
          <Button size="sm" variant="secondary" type="button" onClick={() => exec('italic')}>
            Italic
          </Button>
          <Button size="sm" variant="secondary" type="button" onClick={() => exec('underline')}>
            Underline
          </Button>
          <Button
            size="sm"
            variant="secondary"
            type="button"
            onClick={() => exec('formatBlock', 'h3')}
          >
            Heading
          </Button>
          <Button
            size="sm"
            variant="secondary"
            type="button"
            onClick={() => exec('insertUnorderedList')}
          >
            Bullets
          </Button>
          <Button
            size="sm"
            variant="secondary"
            type="button"
            onClick={() => exec('insertOrderedList')}
          >
            Numbered
          </Button>
          <Button
            size="sm"
            variant="secondary"
            type="button"
            onClick={() => exec('formatBlock', 'blockquote')}
          >
            Quote
          </Button>
          <Button size="sm" variant="ghost" type="button" onClick={() => exec('removeFormat')}>
            Clear
          </Button>
        </div>
        <div className="flex items-center gap-2">
          <Badge tone="info">{activeCount} active editor(s)</Badge>
          <Button size="sm" type="button" onClick={() => void autosave()}>
            Autosave Draft
          </Button>
        </div>
      </div>
      {err && <Alert tone="danger">{err}</Alert>}
      {statusMsg && <Alert tone="success">{statusMsg}</Alert>}
      <div
        ref={editorRef}
        contentEditable
        suppressContentEditableWarning
        aria-label="Rich text contract editor"
        onInput={() => broadcastSync()}
        className="mt-2 min-h-40 rounded-[var(--radius-control)] border border-[var(--color-border-strong)] bg-white p-3 text-sm focus:ring-2 focus:ring-[var(--color-brand)] focus:outline-none"
      />
    </Card>
  )
}
