import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError } from '../../services/api'
import { Badge } from '../../shared/theme'
import { downloadAttachment, retryAttachmentScan } from './api'
import type { FormAttachment } from './types'

const errText = (e: unknown) => (e instanceof ApiError ? e.message : 'Request failed')

interface AttachmentPanelProps {
  attachments: FormAttachment[]
  canRetry: boolean
  onUpdated: () => void
}

export function AttachmentPanel({ attachments, canRetry, onUpdated }: AttachmentPanelProps) {
  const [errorMsg, setErrorMsg] = useState<string | null>(null)
  const [downloadingId, setDownloadingId] = useState<string | null>(null)

  const retryMut = useMutation({
    mutationFn: (attId: string) => retryAttachmentScan(attId),
    onSuccess: () => {
      setErrorMsg(null)
      onUpdated()
    },
    onError: (e) => setErrorMsg(errText(e)),
  })

  const handleDownload = async (att: FormAttachment) => {
    setErrorMsg(null)
    setDownloadingId(att.id)
    try {
      const blob = await downloadAttachment(att.id)
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = att.filename
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
    } catch (e) {
      setErrorMsg(errText(e))
    } finally {
      setDownloadingId(null)
    }
  }

  if (attachments.length === 0) {
    return <p className="text-xs text-[var(--color-ink-muted)]">No attachments uploaded yet.</p>
  }

  return (
    <div className="space-y-2">
      {errorMsg ? (
        <p role="alert" className="text-xs font-medium text-[var(--color-danger-fg)]">
          {errorMsg}
        </p>
      ) : null}
      {attachments.map((att) => (
        <div
          key={att.id}
          className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--radius-control)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 py-2 text-xs"
        >
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium text-[var(--color-ink)]">{att.filename}</span>
            <span className="text-[var(--color-ink-muted)]">({att.content_type})</span>
            <Badge
              tone={
                att.status === 'released'
                  ? 'success'
                  : att.status === 'rejected'
                    ? 'danger'
                    : 'warning'
              }
            >
              {att.status}
            </Badge>
            {att.scan_result ? (
              <span className="text-[var(--color-ink-muted)]">{att.scan_result}</span>
            ) : null}
          </div>
          <div className="flex items-center gap-3">
            {att.status === 'released' ? (
              <button
                type="button"
                disabled={downloadingId === att.id}
                onClick={() => void handleDownload(att)}
                className="font-medium text-[var(--color-link)] underline disabled:opacity-50"
              >
                {downloadingId === att.id ? 'Downloading…' : 'Download'}
              </button>
            ) : null}
            {canRetry && att.status === 'quarantined' ? (
              <button
                type="button"
                disabled={retryMut.isPending}
                onClick={() => retryMut.mutate(att.id)}
                className="font-medium text-[var(--color-link)] underline disabled:opacity-50"
              >
                Retry Scan
              </button>
            ) : null}
          </div>
        </div>
      ))}
    </div>
  )
}
