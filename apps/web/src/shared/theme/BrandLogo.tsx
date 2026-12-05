import logoDark from '../../assets/brand/logo-rooman-dark.webp'
import logoLight from '../../assets/brand/logo-rooman-light.svg'

export interface BrandLogoProps {
  /** Use 'dark' on dark surfaces (#1A1C1E sidebar) and 'light' on light surfaces (#FAFAFA / #FFFFFF). */
  variant?: 'light' | 'dark'
  className?: string
  showProductBadge?: boolean
}

export function BrandLogo({
  variant = 'light',
  className = '',
  showProductBadge = true,
}: BrandLogoProps) {
  const src = variant === 'dark' ? logoLight : logoDark
  const badgeClasses =
    variant === 'dark'
      ? 'border border-white/25 bg-white/10 text-white'
      : 'border border-[var(--color-border-strong)] bg-[var(--color-surface-subtle)] text-[var(--color-ink)]'

  return (
    <span className={`inline-flex items-center gap-2.5 ${className}`.trim()}>
      <img
        src={src}
        alt="Rooman"
        width={123}
        height={32}
        className="h-8 w-auto shrink-0 object-contain"
      />
      {showProductBadge ? (
        <span
          className={`rounded-full px-2 py-0.5 text-xs font-semibold tracking-wide uppercase ${badgeClasses}`}
        >
          Trust
        </span>
      ) : null}
    </span>
  )
}
