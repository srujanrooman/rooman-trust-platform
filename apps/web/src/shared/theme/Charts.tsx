export interface ChartSegment {
  label: string
  value: number
  color: string
}

export function DonutChart({
  segments,
  centerLabel,
  centerValue,
  emptyLabel = 'No records yet',
}: {
  segments: ChartSegment[]
  centerLabel: string
  centerValue: string | number
  emptyLabel?: string
}) {
  const total = segments.reduce((sum, s) => sum + Math.max(0, s.value), 0)
  const radius = 42
  const circumference = 2 * Math.PI * radius
  let offset = 0

  return (
    <div className="flex flex-col items-center gap-5 sm:flex-row sm:items-center">
      <div className="relative flex h-32 w-32 shrink-0 items-center justify-center">
        <svg viewBox="0 0 110 110" className="h-32 w-32 -rotate-90" aria-hidden="true">
          <circle
            cx="55"
            cy="55"
            r={radius}
            fill="none"
            stroke="var(--color-surface-subtle)"
            strokeWidth="12"
          />
          {total > 0
            ? segments.map((seg) => {
                const val = Math.max(0, seg.value)
                if (val === 0) return null
                const dash = (val / total) * circumference
                const currentOffset = offset
                offset += dash
                return (
                  <circle
                    key={seg.label}
                    cx="55"
                    cy="55"
                    r={radius}
                    fill="none"
                    stroke={seg.color}
                    strokeWidth="12"
                    strokeDasharray={`${dash} ${circumference - dash}`}
                    strokeDashoffset={-currentOffset}
                    strokeLinecap="butt"
                  />
                )
              })
            : null}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
          <span className="tabular-nums text-xl font-bold text-[var(--color-ink)]">
            {centerValue}
          </span>
          <span className="text-[11px] font-medium text-[var(--color-ink-muted)]">
            {centerLabel}
          </span>
        </div>
      </div>

      <div className="w-full min-w-0 flex-1 space-y-2">
        {total === 0 ? (
          <p className="text-sm text-[var(--color-ink-muted)]">{emptyLabel}</p>
        ) : (
          segments.map((seg) => {
            const pct = Math.round((Math.max(0, seg.value) / total) * 100)
            return (
              <div key={seg.label} className="flex items-center justify-between gap-2 text-xs">
                <span className="flex min-w-0 items-center gap-2 text-[var(--color-ink)]">
                  <span
                    className="h-2.5 w-2.5 shrink-0 rounded-full"
                    style={{ backgroundColor: seg.color }}
                  />
                  <span className="truncate font-medium">{seg.label}</span>
                </span>
                <span className="tabular-nums shrink-0 font-semibold text-[var(--color-ink-muted)]">
                  {seg.value} ({pct}%)
                </span>
              </div>
            )
          })
        )}
      </div>
    </div>
  )
}

export function HorizontalBarChart({
  items,
  emptyLabel = 'No data available',
}: {
  items: ChartSegment[]
  emptyLabel?: string
}) {
  const max = Math.max(1, ...items.map((i) => i.value))
  if (items.length === 0 || items.every((i) => i.value === 0)) {
    return <p className="text-sm text-[var(--color-ink-muted)]">{emptyLabel}</p>
  }

  return (
    <div className="space-y-3">
      {items.map((item) => {
        const pct = Math.max(4, Math.round((item.value / max) * 100))
        return (
          <div key={item.label} className="space-y-1">
            <div className="flex items-center justify-between text-xs">
              <span className="font-medium text-[var(--color-ink)]">{item.label}</span>
              <span className="tabular-nums font-semibold text-[var(--color-ink-muted)]">
                {item.value}
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-[var(--color-surface-subtle)]">
              <div
                className="h-full rounded-full transition-all"
                style={{ width: `${item.value === 0 ? 0 : pct}%`, backgroundColor: item.color }}
              />
            </div>
          </div>
        )
      })}
    </div>
  )
}

export function ProgressGauge({
  label,
  used,
  limit,
  unit = '',
  color = '#2563eb',
  showCounts = true,
}: {
  label: string
  used: number
  limit: number
  unit?: string
  color?: string
  showCounts?: boolean
}) {
  const pct = limit > 0 ? Math.min(100, Math.round((used / limit) * 100)) : 0
  return (
    <div className="space-y-1.5">
      <div className="flex items-center justify-between text-xs">
        <span className="font-medium text-[var(--color-ink)]">{label}</span>
        <span className="tabular-nums font-semibold text-[var(--color-ink-muted)]">
          {showCounts
            ? `${used.toLocaleString()} / ${limit.toLocaleString()}${unit ? ` ${unit}` : ''} (${pct}%)`
            : `${pct}%`}
        </span>
      </div>
      <div className="h-2.5 w-full overflow-hidden rounded-full bg-[var(--color-surface-subtle)]">
        <div
          className="h-full rounded-full transition-all"
          style={{ width: `${pct}%`, backgroundColor: color }}
        />
      </div>
    </div>
  )
}
