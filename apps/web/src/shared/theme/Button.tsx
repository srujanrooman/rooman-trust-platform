import type { ButtonHTMLAttributes, ReactNode } from 'react'

export type ButtonVariant = 'primary' | 'secondary' | 'danger' | 'ghost'
export type ButtonSize = 'sm' | 'md'

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant
  size?: ButtonSize
  children: ReactNode
}

const VARIANT_CLASSES: Record<ButtonVariant, string> = {
  primary: 'bg-[#1A1C1E] text-white hover:bg-[#2D7A3E] active:scale-[0.99] disabled:opacity-50',
  secondary:
    'border border-[#1A1C1E]/25 bg-white text-[#1A1C1E] hover:bg-[#EFEFEF] active:scale-[0.99] disabled:opacity-50',
  danger: 'bg-[#E85338] text-[#1A1C1E] hover:bg-[#F79E33] active:scale-[0.99] disabled:opacity-50',
  ghost: 'bg-transparent text-[#1A1C1E] hover:bg-[#EFEFEF] active:scale-[0.99] disabled:opacity-50',
}

const SIZE_CLASSES: Record<ButtonSize, string> = {
  sm: 'px-3.5 py-1.5 text-xs font-semibold',
  md: 'px-5 py-2.5 text-sm font-semibold',
}

export function Button({
  variant = 'primary',
  size = 'md',
  type = 'button',
  className = '',
  children,
  ...props
}: ButtonProps) {
  return (
    <button
      type={type}
      className={`inline-flex items-center justify-center gap-2 rounded-[var(--radius-pill)] transition-all duration-150 disabled:cursor-not-allowed ${VARIANT_CLASSES[variant]} ${SIZE_CLASSES[size]} ${className}`.trim()}
      {...props}
    >
      {children}
    </button>
  )
}
