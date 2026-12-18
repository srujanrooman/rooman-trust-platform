import { Button } from './Button'

export interface PaginationProps {
  /** Zero-based index of the first row on the current page. */
  offset: number
  limit: number
  total: number
  onChange: (offset: number) => void
  className?: string
}

/** Previous/Next controls for server-paged lists (`{items, total, limit, offset}`). */
export function Pagination({ offset, limit, total, onChange, className = '' }: PaginationProps) {
  if (total <= 0) return null
  const start = offset + 1
  const end = Math.min(offset + limit, total)
  const hasPrev = offset > 0
  const hasNext = offset + limit < total
  return (
    <nav
      aria-label="Pagination"
      className={`flex items-center justify-between gap-3 text-sm text-[var(--color-ink-muted)] ${className}`.trim()}
    >
      <span aria-live="polite">
        Showing {start}–{end} of {total}
      </span>
      <div className="flex gap-2">
        <Button
          variant="secondary"
          size="sm"
          disabled={!hasPrev}
          onClick={() => onChange(Math.max(0, offset - limit))}
        >
          Previous
        </Button>
        <Button
          variant="secondary"
          size="sm"
          disabled={!hasNext}
          onClick={() => onChange(offset + limit)}
        >
          Next
        </Button>
      </div>
    </nav>
  )
}
