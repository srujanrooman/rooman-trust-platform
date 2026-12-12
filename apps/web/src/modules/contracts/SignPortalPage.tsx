import { useCallback, useEffect, useRef, useState } from 'react'
import { useParams } from 'react-router-dom'

interface SignerSessionData {
  envelope_id: string
  title: string
  status: string
  signing_order: string
  signature_assurance_level: string
  assurance_notice: string
  document_sha256: string
  expires_at: string | null
  is_turn: boolean
  signer: {
    id: string
    name: string
    email: string
    role: string
    status: string
    otp_verified: boolean
    signed_at: string | null
  }
  fields: Array<{
    id: string
    field_type: string
    label: string
    page_no: number
    required: boolean
    value: string | null
  }>
}

export function SignPortalPage() {
  const { token } = useParams<{ token: string }>()
  const [session, setSession] = useState<SignerSessionData | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [otpCode, setOtpCode] = useState('')
  const [otpSent, setOtpSent] = useState(false)
  const [signatureType, setSignatureType] = useState<'typed' | 'drawn'>('typed')
  const [typedSignature, setTypedSignature] = useState('')
  const [drawnDataUrl, setDrawnDataUrl] = useState('')
  const [consentAccepted, setConsentAccepted] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [receipt, setReceipt] = useState<{
    signed_at: string
    signed_document_sha256: string | null
    envelope_status: string
  } | null>(null)

  const canvasRef = useRef<HTMLCanvasElement | null>(null)
  const drawingRef = useRef(false)

  const loadSession = useCallback(async () => {
    if (!token) return
    setLoading(true)
    setError(null)
    try {
      const res = await fetch(`/api/v1/sign/sessions/${encodeURIComponent(token)}`)
      const data = await res.json()
      if (!res.ok) {
        setError(data.detail || 'Unable to load signing session')
      } else {
        setSession(data)
        setTypedSignature(data.signer?.name || '')
      }
    } catch {
      setError('Network error while loading Rooman Sign session')
    } finally {
      setLoading(false)
    }
  }, [token])

  useEffect(() => {
    void loadSession()
  }, [loadSession])

  async function handleSendOtp() {
    if (!token) return
    setError(null)
    const res = await fetch(`/api/v1/sign/sessions/${encodeURIComponent(token)}/otp`, {
      method: 'POST',
    })
    const data = await res.json()
    if (!res.ok) {
      setError(data.detail || 'Failed to send verification code')
      return
    }
    setOtpSent(true)
  }

  async function handleVerifyOtp() {
    if (!token || !otpCode.trim()) return
    setError(null)
    const res = await fetch(`/api/v1/sign/sessions/${encodeURIComponent(token)}/otp/verify`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ otp_code: otpCode.trim() }),
    })
    const data = await res.json()
    if (!res.ok) {
      setError(data.detail || 'Invalid verification code')
      return
    }
    await loadSession()
  }

  function startDraw(e: React.PointerEvent<HTMLCanvasElement>) {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    drawingRef.current = true
    const rect = canvas.getBoundingClientRect()
    ctx.beginPath()
    ctx.moveTo(e.clientX - rect.left, e.clientY - rect.top)
  }

  function moveDraw(e: React.PointerEvent<HTMLCanvasElement>) {
    if (!drawingRef.current || !canvasRef.current) return
    const ctx = canvasRef.current.getContext('2d')
    if (!ctx) return
    const rect = canvasRef.current.getBoundingClientRect()
    ctx.lineWidth = 2
    ctx.lineCap = 'round'
    ctx.strokeStyle = '#0f172a'
    ctx.lineTo(e.clientX - rect.left, e.clientY - rect.top)
    ctx.stroke()
  }

  function endDraw() {
    if (!drawingRef.current || !canvasRef.current) return
    drawingRef.current = false
    setDrawnDataUrl(canvasRef.current.toDataURL('image/png'))
  }

  function clearCanvas() {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')
    if (!ctx) return
    ctx.clearRect(0, 0, canvas.width, canvas.height)
    setDrawnDataUrl('')
  }

  async function handleSubmitSignature(e: React.FormEvent) {
    e.preventDefault()
    if (!token) return
    const sigVal = signatureType === 'typed' ? typedSignature.trim() : drawnDataUrl
    if (!sigVal) {
      setError('Please provide your signature before submitting.')
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      const res = await fetch(`/api/v1/sign/sessions/${encodeURIComponent(token)}/submit`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          signature_type: signatureType,
          signature_value: sigVal,
          consent_accepted: consentAccepted,
        }),
      })
      const data = await res.json()
      if (!res.ok) {
        setError(data.detail || 'Signature submission failed')
        return
      }
      setReceipt(data)
      await loadSession()
    } finally {
      setSubmitting(false)
    }
  }

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
        <div className="text-slate-600 text-sm">Loading Rooman Sign session...</div>
      </div>
    )
  }

  if (!session) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-6">
        <div className="max-w-md w-full bg-white border border-slate-200 rounded-xl p-6 shadow-sm">
          <h1 className="text-lg font-semibold text-slate-900">Rooman Sign</h1>
          <p className="mt-2 text-sm text-red-600">{error || 'Invalid signing link'}</p>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-slate-50 py-10 px-4">
      <div className="max-w-2xl mx-auto bg-white border border-slate-200 rounded-2xl shadow-sm p-6 space-y-6">
        <header className="border-b border-slate-200 pb-4">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold uppercase tracking-wider text-indigo-700 bg-indigo-50 px-2.5 py-1 rounded">
              Rooman Sign
            </span>
            <span className="text-xs text-slate-500">Status: {session.status}</span>
          </div>
          <h1 className="mt-3 text-xl font-semibold text-slate-900">{session.title}</h1>
          <p className="mt-1 text-xs text-slate-500 break-all">
            Document SHA-256: <code className="font-mono">{session.document_sha256}</code>
          </p>
          <div className="mt-3 rounded-lg bg-amber-50 border border-amber-200 p-3 text-xs text-amber-900">
            <strong>Assurance Notice:</strong> {session.assurance_notice}
          </div>
        </header>

        {error && (
          <div className="rounded-lg bg-red-50 border border-red-200 p-3 text-sm text-red-700">
            {error}
          </div>
        )}

        <section className="text-sm text-slate-700 space-y-1">
          <div>
            <strong>Signer:</strong> {session.signer.name} ({session.signer.email})
          </div>
          <div>
            <strong>Role:</strong> {session.signer.role} &middot; <strong>Order:</strong>{' '}
            {session.signing_order}
          </div>
        </section>

        {receipt || session.signer.signed_at ? (
          <div className="rounded-xl bg-emerald-50 border border-emerald-200 p-4 space-y-2">
            <h2 className="text-sm font-semibold text-emerald-900">Signature Recorded</h2>
            <p className="text-xs text-emerald-800">
              Signed at: {receipt?.signed_at || session.signer.signed_at}
            </p>
            {receipt?.signed_document_sha256 && (
              <p className="text-xs text-emerald-800 break-all">
                Signed PDF SHA-256: <code>{receipt.signed_document_sha256}</code>
              </p>
            )}
          </div>
        ) : !session.is_turn ? (
          <div className="rounded-xl bg-slate-100 border border-slate-200 p-4 text-sm text-slate-700">
            This envelope uses sequential signing. You will be able to sign once earlier signers
            complete their signature.
          </div>
        ) : !session.signer.otp_verified ? (
          <section className="rounded-xl border border-slate-200 p-4 space-y-3">
            <h2 className="text-sm font-semibold text-slate-900">
              Step 1: Verify Your Email with One-Time Code
            </h2>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={handleSendOtp}
                className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700"
              >
                {otpSent ? 'Resend OTP' : 'Send Email OTP'}
              </button>
              <input
                type="text"
                value={otpCode}
                onChange={(e) => setOtpCode(e.target.value)}
                placeholder="Enter 6-digit OTP"
                className="px-3 py-1.5 border border-slate-300 rounded-lg text-sm w-40"
              />
              <button
                type="button"
                onClick={handleVerifyOtp}
                className="px-3 py-1.5 rounded-lg bg-slate-900 text-white text-xs font-medium hover:bg-slate-800"
              >
                Verify OTP
              </button>
            </div>
          </section>
        ) : (
          <form onSubmit={handleSubmitSignature} className="space-y-4">
            <h2 className="text-sm font-semibold text-slate-900">
              Step 2: Capture Simple Electronic Signature
            </h2>
            <div className="flex gap-3 text-sm">
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="radio"
                  name="sigType"
                  checked={signatureType === 'typed'}
                  onChange={() => setSignatureType('typed')}
                />
                Typed Signature
              </label>
              <label className="flex items-center gap-1.5 cursor-pointer">
                <input
                  type="radio"
                  name="sigType"
                  checked={signatureType === 'drawn'}
                  onChange={() => setSignatureType('drawn')}
                />
                Drawn Signature
              </label>
            </div>

            {signatureType === 'typed' ? (
              <input
                type="text"
                value={typedSignature}
                onChange={(e) => setTypedSignature(e.target.value)}
                placeholder="Type your full legal name"
                className="w-full px-3 py-2 border border-slate-300 rounded-lg text-base font-serif italic"
              />
            ) : (
              <div className="space-y-2">
                <canvas
                  ref={canvasRef}
                  width={480}
                  height={140}
                  onPointerDown={startDraw}
                  onPointerMove={moveDraw}
                  onPointerUp={endDraw}
                  onPointerLeave={endDraw}
                  className="border border-slate-300 rounded-lg bg-white touch-none w-full max-w-[480px]"
                />
                <button
                  type="button"
                  onClick={clearCanvas}
                  className="text-xs text-slate-600 underline"
                >
                  Clear drawing
                </button>
              </div>
            )}

            <label className="flex items-start gap-2 text-xs text-slate-700 cursor-pointer">
              <input
                type="checkbox"
                checked={consentAccepted}
                onChange={(e) => setConsentAccepted(e.target.checked)}
                className="mt-0.5"
              />
              <span>
                I consent to execute this document electronically via Rooman Sign (Simple Electronic
                Signature). I understand this is not Aadhaar eSign or a licensed DSC.
              </span>
            </label>

            <button
              type="submit"
              disabled={submitting || !consentAccepted}
              className="px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium disabled:opacity-50 hover:bg-indigo-700"
            >
              {submitting ? 'Signing...' : 'Sign Document'}
            </button>
          </form>
        )}
      </div>
    </div>
  )
}
