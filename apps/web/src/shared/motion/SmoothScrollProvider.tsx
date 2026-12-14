import gsap from 'gsap'
import { ScrollTrigger } from 'gsap/ScrollTrigger'
import Lenis from 'lenis'
import { useEffect, useRef, type ReactNode } from 'react'
import { useLocation } from 'react-router-dom'
import { usePrefersReducedMotion } from './usePrefersReducedMotion'

let scrollTriggerRegistered = false
function ensureScrollTrigger() {
  if (
    !scrollTriggerRegistered &&
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function'
  ) {
    gsap.registerPlugin(ScrollTrigger)
    scrollTriggerRegistered = true
  }
}

function shouldPreventSmoothScroll(node: HTMLElement): boolean {
  return Boolean(
    node.closest(
      '[role="dialog"], [data-lenis-prevent], textarea, select, [data-scroll-container="true"], .overflow-x-auto, .overflow-y-auto, aside',
    ),
  )
}

export function SmoothScrollProvider({ children }: { children: ReactNode }) {
  const reducedMotion = usePrefersReducedMotion()
  const { pathname } = useLocation()
  const lenisRef = useRef<Lenis | null>(null)

  useEffect(() => {
    if (
      reducedMotion ||
      typeof window === 'undefined' ||
      typeof window.matchMedia !== 'function' ||
      navigator.userAgent.includes('jsdom')
    ) {
      return
    }

    ensureScrollTrigger()
    const lenis = new Lenis({
      duration: 1.05,
      easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
      smoothWheel: true,
      prevent: shouldPreventSmoothScroll,
    })
    lenisRef.current = lenis

    const onScroll = () => ScrollTrigger.update()
    lenis.on('scroll', onScroll)

    const tick = (time: number) => {
      lenis.raf(time * 1000)
    }
    gsap.ticker.add(tick)
    gsap.ticker.lagSmoothing(0)

    return () => {
      gsap.ticker.remove(tick)
      lenis.off('scroll', onScroll)
      lenis.destroy()
      lenisRef.current = null
    }
  }, [reducedMotion])

  useEffect(() => {
    if (lenisRef.current) {
      lenisRef.current.scrollTo(0, { immediate: true })
    } else if (
      typeof window !== 'undefined' &&
      !navigator.userAgent.includes('jsdom') &&
      typeof window.scrollTo === 'function'
    ) {
      window.scrollTo(0, 0)
    }
    const id = window.requestAnimationFrame(() => {
      if (scrollTriggerRegistered) ScrollTrigger.refresh()
    })
    return () => window.cancelAnimationFrame(id)
  }, [pathname])

  return <>{children}</>
}
