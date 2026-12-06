import type { SVGProps } from 'react'

type IconProps = SVGProps<SVGSVGElement>

export function IconDashboard(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <rect x="2.5" y="2.5" width="6" height="6.5" rx="1.5" />
      <rect x="11.5" y="2.5" width="6" height="4.5" rx="1.5" />
      <rect x="11.5" y="10" width="6" height="7.5" rx="1.5" />
      <rect x="2.5" y="12" width="6" height="5.5" rx="1.5" />
    </svg>
  )
}

export function IconVendors(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <path d="M3 16.5V5.5a1.5 1.5 0 0 1 1.5-1.5h5A1.5 1.5 0 0 1 11 5.5v11" strokeLinecap="round" />
      <path d="M11 8.5h4.5A1.5 1.5 0 0 1 17 10v6.5" strokeLinecap="round" />
      <path d="M1.5 16.5h17" strokeLinecap="round" />
      <path d="M5.5 7.5h3M5.5 10.5h3M13.5 11.5h1.5" strokeLinecap="round" />
    </svg>
  )
}

export function IconContracts(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <path d="M5.5 2.5h6l4 4V16a1.5 1.5 0 0 1-1.5 1.5h-8.5A1.5 1.5 0 0 1 4 16V4a1.5 1.5 0 0 1 1.5-1.5Z" />
      <path d="M11.5 2.5v4h4" />
      <path d="M7 10h6M7 13h4" strokeLinecap="round" />
    </svg>
  )
}

export function IconForms(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <rect x="3" y="3" width="14" height="14" rx="2" />
      <path d="M6.5 7.5h7M6.5 10.5h7M6.5 13.5h4.5" strokeLinecap="round" />
    </svg>
  )
}

export function IconVault(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <rect x="3.5" y="9" width="13" height="8.5" rx="2" />
      <path d="M6.5 9V6.5a3.5 3.5 0 0 1 7 0V9" strokeLinecap="round" />
      <circle cx="10" cy="13.2" r="1.2" fill="currentColor" stroke="none" />
    </svg>
  )
}

export function IconAi(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <path
        d="m10 2.5 1.6 4.4L16 8.5l-4.4 1.6L10 14.5l-1.6-4.4L4 8.5l4.4-1.6L10 2.5Z"
        strokeLinejoin="round"
      />
      <path d="M15.5 14v3M14 15.5h3" strokeLinecap="round" />
    </svg>
  )
}

export function IconCompliance(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <path
        d="M10 2.5 16 5v4.8c0 3.7-2.6 6.8-6 7.7-3.4-.9-6-4-6-7.7V5l6-2.5Z"
        strokeLinejoin="round"
      />
      <path d="m7.5 10.2 1.8 1.8 3.4-3.6" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function IconAudit(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <circle cx="10" cy="10" r="7" />
      <path d="M10 6.2V10l2.5 1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

export function IconTeam(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <circle cx="7.5" cy="6.8" r="2.6" />
      <path d="M2.8 16.2a4.7 4.7 0 0 1 9.4 0" strokeLinecap="round" />
      <circle cx="14" cy="7.8" r="2" />
      <path d="M13.5 12.2a3.7 3.7 0 0 1 3.7 3.7" strokeLinecap="round" />
    </svg>
  )
}

export function IconSettings(props: IconProps) {
  return (
    <svg
      viewBox="0 0 20 20"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      aria-hidden="true"
      {...props}
    >
      <circle cx="10" cy="10" r="2.6" />
      <path
        d="M10 2.8v1.7M10 15.5v1.7M2.8 10h1.7M15.5 10h1.7M4.9 4.9l1.2 1.2M13.9 13.9l1.2 1.2M15.1 4.9l-1.2 1.2M6.1 13.9l-1.2 1.2"
        strokeLinecap="round"
      />
    </svg>
  )
}
