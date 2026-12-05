import type { HTMLAttributes, ReactNode } from 'react'

export type AlertTone = 'info' | 'success' | 'warning' | 'danger'

export interface AlertProps extends HTMLAttributes<HTMLDivElement> {
  tone?: AlertTone
  title?: string
  children: ReactNode
}

const ALERT_CLASSES: Record<AlertTone, string> = {
  info: 'border-[var(--color-info-fg)]/20 bg-[var(--color-info-bg)] text-[var(--color-info-fg)]',
  success:
    'border-[var(--color-success-fg)]/20 bg-[var(--color-success-bg)] text-[var(--color-success-fg)]',
  warning:
    'border-[var(--color-warning-fg)]/20 bg-[var(--color-warning-bg)] text-[var(--color-warning-fg)]',
  danger:
    'border-[var(--color-danger-fg)]/20 bg-[var(--color-danger-bg)] text-[var(--color-danger-fg)]',
}

export function Alert({ tone = 'info', title, className = '', children, ...props }: AlertProps) {
  const role = tone === 'danger' || tone === 'warning' ? 'alert' : 'status'

  return (
    <div
      role={role}
      className={`rounded-[var(--radius-control)] border px-4 py-3 text-sm ${ALERT_CLASSES[tone]} ${className}`.trim()}
      {...props}
    >
      {title ? <div className="mb-1 font-semibold">{title}</div> : null}
      <div>{children}</div>
    </div>
  )
}
