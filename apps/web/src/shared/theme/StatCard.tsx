import type { ReactNode } from 'react'

type Accent = 'brand' | 'blue' | 'success' | 'warning' | 'danger' | 'gold'

const ACCENT_BAR: Record<Accent, string> = {
  brand: 'bg-[#1A1C1E]',
  blue: 'bg-[#508CCC]',
  success: 'bg-[#2D7A3E]',
  warning: 'bg-[#F79E33]',
  danger: 'bg-[#E85338]',
  gold: 'bg-[#F9D460]',
}

const ICON_BG: Record<Accent, string> = {
  brand: 'bg-[#EFEFEF] text-[#1A1C1E]',
  blue: 'bg-[#508CCC]/20 text-[#1A1C1E]',
  success: 'bg-[#4EBF5B]/25 text-[#1A1C1E]',
  warning: 'bg-[#F79E33]/25 text-[#1A1C1E]',
  danger: 'bg-[#E85338]/20 text-[#1A1C1E]',
  gold: 'bg-[#F9D460]/40 text-[#1A1C1E]',
}

export interface StatCardProps {
  label: string
  value: string | number
  hint?: string
  icon?: ReactNode
  accent?: Accent
  progress?: number
}

export function StatCard({ label, value, hint, icon, accent = 'blue', progress }: StatCardProps) {
  const clamped = progress !== undefined ? Math.max(0, Math.min(100, progress)) : undefined
  return (
    <div className="relative overflow-hidden rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface-elevated)] p-5 shadow-[var(--shadow-card)] transition-shadow hover:shadow-[var(--shadow-card-hover)]">
      <div className={`absolute inset-x-0 top-0 h-0.5 ${ACCENT_BAR[accent]}`} aria-hidden="true" />
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          <p className="text-xs font-semibold tracking-wide text-[var(--color-ink-muted)]">
            {label}
          </p>
          <p className="tabular-nums mt-2 text-2xl font-bold tracking-tight text-[var(--color-ink)]">
            {value}
          </p>
          {hint ? <p className="mt-1 text-xs text-[var(--color-ink-muted)]">{hint}</p> : null}
        </div>
        {icon ? (
          <div
            className={`flex h-10 w-10 shrink-0 items-center justify-center rounded-lg ${ICON_BG[accent]}`}
          >
            {icon}
          </div>
        ) : null}
      </div>
      {clamped !== undefined ? (
        <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-[var(--color-surface-subtle)]">
          <div
            className={`h-full rounded-full transition-all ${ACCENT_BAR[accent]}`}
            style={{ width: `${clamped}%` }}
          />
        </div>
      ) : null}
    </div>
  )
}
