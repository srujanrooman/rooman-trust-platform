import type { HTMLAttributes, ReactNode } from 'react'

export type BadgeTone = 'neutral' | 'info' | 'success' | 'warning' | 'danger' | 'accent'

export interface BadgeProps extends HTMLAttributes<HTMLSpanElement> {
  tone?: BadgeTone
  children: ReactNode
}

const TONE_CLASSES: Record<BadgeTone, string> = {
  neutral:
    'bg-[var(--color-surface-subtle)] text-[var(--color-ink-muted)] border-[var(--color-border)]',
  info: 'bg-[var(--color-info-bg)] text-[var(--color-info-fg)] border-transparent',
  success: 'bg-[var(--color-success-bg)] text-[var(--color-success-fg)] border-transparent',
  warning: 'bg-[var(--color-warning-bg)] text-[var(--color-warning-fg)] border-transparent',
  danger: 'bg-[var(--color-danger-bg)] text-[var(--color-danger-fg)] border-transparent',
  accent: 'bg-[var(--color-brand-accent)] text-[var(--color-ink)] border-transparent',
}

export function Badge({ tone = 'neutral', className = '', children, ...props }: BadgeProps) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-[var(--radius-pill)] border px-2.5 py-0.5 text-xs font-medium ${TONE_CLASSES[tone]} ${className}`.trim()}
      {...props}
    >
      {children}
    </span>
  )
}
