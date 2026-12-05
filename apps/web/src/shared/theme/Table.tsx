import type {
  HTMLAttributes,
  ReactNode,
  TableHTMLAttributes,
  TdHTMLAttributes,
  ThHTMLAttributes,
} from 'react'

export function TableContainer({
  children,
  className = '',
  ...props
}: HTMLAttributes<HTMLDivElement> & { children: ReactNode }) {
  return (
    <div
      className={`overflow-x-auto rounded-[var(--radius-card)] border border-[var(--color-border)] bg-[var(--color-surface-elevated)] shadow-[var(--shadow-card)] ${className}`.trim()}
      {...props}
    >
      {children}
    </div>
  )
}

export function Table({
  children,
  className = '',
  ...props
}: TableHTMLAttributes<HTMLTableElement> & { children: ReactNode }) {
  return (
    <table className={`w-full border-collapse text-left text-sm ${className}`.trim()} {...props}>
      {children}
    </table>
  )
}

export function Th({
  children,
  className = '',
  ...props
}: ThHTMLAttributes<HTMLTableCellElement> & { children: ReactNode }) {
  return (
    <th
      className={`border-b border-[var(--color-border)] bg-[var(--color-surface-subtle)] px-4 py-3 text-xs font-semibold tracking-wider text-[var(--color-ink-muted)] uppercase ${className}`.trim()}
      {...props}
    >
      {children}
    </th>
  )
}

export function Td({
  children,
  className = '',
  ...props
}: TdHTMLAttributes<HTMLTableCellElement> & { children: ReactNode }) {
  return (
    <td
      className={`border-b border-[var(--color-border)] px-4 py-3 text-[var(--color-ink)] ${className}`.trim()}
      {...props}
    >
      {children}
    </td>
  )
}
