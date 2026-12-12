import gsap from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import { useEffect, useRef, type ReactNode } from 'react'
import { usePrefersReducedMotion } from './usePrefersReducedMotion'

let stRegistered = false
function ensureScrollTrigger() {
  if (!stRegistered && typeof window !== 'undefined' && typeof window.matchMedia === 'function') {
    gsap.registerPlugin(ScrollTrigger)
    stRegistered = true
  }
}

interface RevealSectionProps {
  children: ReactNode
  className?: string
  delay?: number
  y?: number
}

export function RevealSection({ children, className = '', delay = 0, y = 14 }: RevealSectionProps) {
  const ref = useRef<HTMLDivElement | null>(null)
  const reducedMotion = usePrefersReducedMotion()

  useEffect(() => {
    const el = ref.current
    if (
      !el ||
      reducedMotion ||
      typeof window === 'undefined' ||
      typeof window.matchMedia !== 'function' ||
      navigator.userAgent.includes('jsdom')
    ) {
      return
    }
    ensureScrollTrigger()
    const ctx = gsap.context(() => {
      gsap.fromTo(
        el,
        { opacity: 0, y },
        {
          opacity: 1,
          y: 0,
          duration: 0.48,
          delay,
          ease: 'power2.out',
          clearProps: 'transform,opacity',
          scrollTrigger: {
            trigger: el,
            start: 'top 92%',
            once: true,
          },
        },
      )
    }, ref)
    return () => ctx.revert()
  }, [delay, y, reducedMotion])

  return (
    <div ref={ref} className={className}>
      {children}
    </div>
  )
}

interface StaggerGridProps {
  children: ReactNode
  className?: string
  stagger?: number
}

export function StaggerGrid({ children, className = '', stagger = 0.05 }: StaggerGridProps) {
  const ref = useRef<HTMLDivElement | null>(null)
  const reducedMotion = usePrefersReducedMotion()

  useEffect(() => {
    const el = ref.current
    if (
      !el ||
      reducedMotion ||
      typeof window === 'undefined' ||
      navigator.userAgent.includes('jsdom')
    ) {
      return
    }
    const targets = Array.from(el.children)
    if (targets.length === 0) return

    const ctx = gsap.context(() => {
      gsap.fromTo(
        targets,
        { opacity: 0, y: 12 },
        {
          opacity: 1,
          y: 0,
          duration: 0.42,
          stagger,
          ease: 'power2.out',
          clearProps: 'transform,opacity',
          scrollTrigger: {
            trigger: el,
            start: 'top 92%',
            once: true,
          },
        },
      )
    }, ref)
    return () => ctx.revert()
  }, [stagger, reducedMotion])

  return (
    <div ref={ref} className={className}>
      {children}
    </div>
  )
}
