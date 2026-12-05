import { useMutation } from '@tanstack/react-query'
import { useState } from 'react'
import { ApiError } from '../../services/api'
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
    return <p className="text-xs text-slate-500">No attachments uploaded yet.</p>
  }

  return (
    <div className="space-y-2">
      {errorMsg && (
        <p role="alert" className="text-xs text-red-700">
          {errorMsg}
        </p>
      )}
      {attachments.map((att) => (
        <div
          key={att.id}
          className="flex flex-wrap items-center justify-between gap-2 rounded border bg-slate-50 px-3 py-2 text-xs"
        >
          <div>
            <span className="font-medium">{att.filename}</span>
            <span className="ml-2 text-slate-500">({att.content_type})</span>
            <span
              className={`ml-2 rounded px-1.5 py-0.5 font-medium ${
                att.status === 'released'
                  ? 'bg-emerald-100 text-emerald-800'
                  : att.status === 'rejected'
                    ? 'bg-red-100 text-red-800'
                    : 'bg-amber-100 text-amber-800'
              }`}
            >
              {att.status}
            </span>
            {att.scan_result && <span className="ml-2 text-slate-600">{att.scan_result}</span>}
          </div>
          <div className="flex items-center gap-2">
            {att.status === 'released' && (
              <button
                type="button"
                disabled={downloadingId === att.id}
                onClick={() => void handleDownload(att)}
                className="text-brand underline disabled:opacity-50"
              >
                {downloadingId === att.id ? 'Downloading…' : 'Download'}
              </button>
            )}
            {canRetry && att.status === 'quarantined' && (
              <button
                type="button"
                disabled={retryMut.isPending}
                onClick={() => retryMut.mutate(att.id)}
                className="text-brand underline disabled:opacity-50"
              >
                Retry Scan
              </button>
            )}
          </div>
        </div>
      ))}
    </div>
  )
}
