import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import * as THREE from 'three'
import { usePrefersReducedMotion } from './usePrefersReducedMotion'

export type SceneVariant = 'governance' | 'auth' | 'ai'

interface GovernanceSceneProps {
  variant?: SceneVariant
  className?: string
}

function hasWebGL(): boolean {
  if (typeof window === 'undefined' || navigator.userAgent.includes('jsdom')) {
    return false
  }
  try {
    const testCanvas = document.createElement('canvas')
    return Boolean(
      testCanvas.getContext('webgl2') ||
      testCanvas.getContext('webgl') ||
      testCanvas.getContext('experimental-webgl'),
    )
  } catch {
    return false
  }
}

function StaticSceneFallback({ className = '' }: { className?: string }) {
  return (
    <div
      data-webgl-fallback="true"
      aria-hidden="true"
      className={`relative flex items-center justify-center overflow-hidden ${className}`}
    >
      <svg viewBox="0 0 220 220" className="h-full w-full max-h-[210px] opacity-90">
        <defs>
          <linearGradient id="rtSceneGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#508CCC" stopOpacity="0.85" />
            <stop offset="100%" stopColor="#6D73C2" stopOpacity="0.85" />
          </linearGradient>
        </defs>
        <circle
          cx="110"
          cy="110"
          r="82"
          fill="none"
          stroke="#508CCC"
          strokeOpacity="0.3"
          strokeWidth="1.5"
          strokeDasharray="5 5"
        />
        <circle
          cx="110"
          cy="110"
          r="56"
          fill="none"
          stroke="#4EBF5B"
          strokeOpacity="0.4"
          strokeWidth="1.5"
        />
        <polygon
          points="110,44 166,78 166,142 110,176 54,142 54,78"
          fill="url(#rtSceneGrad)"
          fillOpacity="0.22"
          stroke="#508CCC"
          strokeWidth="2"
        />
        <circle cx="110" cy="44" r="4.5" fill="#4EBF5B" />
        <circle cx="166" cy="142" r="4.5" fill="#F9D460" />
        <circle cx="54" cy="142" r="4.5" fill="#508CCC" />
      </svg>
    </div>
  )
}

export function GovernanceSceneCanvas({
  variant = 'governance',
  className = '',
}: GovernanceSceneProps) {
  const containerRef = useRef<HTMLDivElement | null>(null)
  const reducedMotion = usePrefersReducedMotion()
  const [webglReady, setWebglReady] = useState<boolean>(() => hasWebGL())

  useEffect(() => {
    const container = containerRef.current
    if (!container || !webglReady) return

    let renderer: THREE.WebGLRenderer | null = null
    let rafId = 0
    let isVisible = true
    let pointerX = 0
    let pointerY = 0

    try {
      renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: 'low-power',
      })
    } catch {
      setWebglReady(false)
      return
    }

    const isMobile = window.innerWidth < 768
    const dpr = Math.min(window.devicePixelRatio || 1, isMobile ? 1.25 : 2)
    renderer.setPixelRatio(dpr)
    renderer.setClearColor(0x000000, 0)

    const width = Math.max(container.clientWidth, 180)
    const height = Math.max(container.clientHeight, 160)
    renderer.setSize(width, height)
    renderer.domElement.style.display = 'block'
    renderer.domElement.style.width = '100%'
    renderer.domElement.style.height = '100%'
    container.appendChild(renderer.domElement)

    const scene = new THREE.Scene()
    const camera = new THREE.PerspectiveCamera(42, width / height, 0.1, 100)
    camera.position.set(0, 0, 5.2)

    const ambient = new THREE.AmbientLight(0xffffff, 0.85)
    const keyLight = new THREE.DirectionalLight(0x508ccc, 1.4)
    keyLight.position.set(3, 4, 4)
    const rimLight = new THREE.PointLight(0x4ebf5b, 1.1, 12)
    rimLight.position.set(-3, -2, 3)
    scene.add(ambient, keyLight, rimLight)

    const root = new THREE.Group()
    scene.add(root)

    const primaryColor = variant === 'ai' ? 0x6d73c2 : variant === 'auth' ? 0x2d7a3e : 0x508ccc
    const coreGeo = new THREE.IcosahedronGeometry(1.12, 1)
    const coreMat = new THREE.MeshStandardMaterial({
      color: primaryColor,
      roughness: 0.32,
      metalness: 0.28,
      transparent: true,
      opacity: 0.86,
      flatShading: true,
    })
    const coreMesh = new THREE.Mesh(coreGeo, coreMat)
    root.add(coreMesh)

    const wireGeo = new THREE.IcosahedronGeometry(1.36, 1)
    const wireMat = new THREE.MeshBasicMaterial({
      color: 0x93c5fd,
      wireframe: true,
      transparent: true,
      opacity: 0.28,
    })
    const wireMesh = new THREE.Mesh(wireGeo, wireMat)
    root.add(wireMesh)

    const ringGeo = new THREE.TorusGeometry(1.85, 0.02, 12, isMobile ? 40 : 72)
    const ringMat = new THREE.MeshBasicMaterial({
      color: 0x4ebf5b,
      transparent: true,
      opacity: 0.45,
    })
    const ringMesh = new THREE.Mesh(ringGeo, ringMat)
    ringMesh.rotation.x = Math.PI / 2.6
    ringMesh.rotation.y = Math.PI / 6
    root.add(ringMesh)

    const nodeCount = isMobile ? 4 : 7
    const nodeGeo = new THREE.SphereGeometry(0.08, 12, 12)
    const nodeMats = [
      new THREE.MeshStandardMaterial({
        color: 0xf9d460,
        emissive: 0xf9d460,
        emissiveIntensity: 0.35,
      }),
      new THREE.MeshStandardMaterial({
        color: 0x4ebf5b,
        emissive: 0x4ebf5b,
        emissiveIntensity: 0.35,
      }),
      new THREE.MeshStandardMaterial({
        color: 0x508ccc,
        emissive: 0x508ccc,
        emissiveIntensity: 0.35,
      }),
    ]
    const satellites: THREE.Mesh[] = []
    for (let i = 0; i < nodeCount; i++) {
      const angle = (i / nodeCount) * Math.PI * 2
      const radius = 1.9 + (i % 2) * 0.25
      const sat = new THREE.Mesh(nodeGeo, nodeMats[i % nodeMats.length])
      sat.position.set(
        Math.cos(angle) * radius,
        Math.sin(angle * 1.4) * 0.65,
        Math.sin(angle) * radius * 0.6,
      )
      root.add(sat)
      satellites.push(sat)
    }

    const onPointerMove = (e: PointerEvent) => {
      const rect = container.getBoundingClientRect()
      if (!rect.width || !rect.height) return
      pointerX = ((e.clientX - rect.left) / rect.width - 0.5) * 0.45
      pointerY = ((e.clientY - rect.top) / rect.height - 0.5) * 0.35
    }
    container.addEventListener('pointermove', onPointerMove, { passive: true })

    const resizeObs =
      typeof ResizeObserver !== 'undefined'
        ? new ResizeObserver(() => {
            if (!renderer || !container) return
            const w = Math.max(container.clientWidth, 180)
            const h = Math.max(container.clientHeight, 160)
            camera.aspect = w / h
            camera.updateProjectionMatrix()
            renderer.setSize(w, h)
          })
        : null
    resizeObs?.observe(container)

    const visObs =
      typeof IntersectionObserver !== 'undefined'
        ? new IntersectionObserver(
            (entries) => {
              isVisible = entries.some((en) => en.isIntersecting)
            },
            { threshold: 0.05 },
          )
        : null
    visObs?.observe(container)

    const onVisChange = () => {
      if (document.hidden) isVisible = false
    }
    document.addEventListener('visibilitychange', onVisChange)

    const renderFrame = (elapsed: number) => {
      if (!renderer) return
      if (!reducedMotion) {
        coreMesh.rotation.y = elapsed * 0.22
        coreMesh.rotation.x = Math.sin(elapsed * 0.18) * 0.14
        wireMesh.rotation.y = -elapsed * 0.14
        ringMesh.rotation.z = elapsed * 0.16
        root.rotation.y += (pointerX - root.rotation.y) * 0.04
        root.rotation.x += (pointerY - root.rotation.x) * 0.04
      }
      renderer.render(scene, camera)
    }

    if (reducedMotion) {
      renderFrame(0.6)
    } else {
      const start = performance.now()
      const animate = (now: number) => {
        rafId = window.requestAnimationFrame(animate)
        if (!isVisible || document.hidden) return
        renderFrame((now - start) / 1000)
      }
      rafId = window.requestAnimationFrame(animate)
    }

    return () => {
      if (rafId) window.cancelAnimationFrame(rafId)
      container.removeEventListener('pointermove', onPointerMove)
      document.removeEventListener('visibilitychange', onVisChange)
      resizeObs?.disconnect()
      visObs?.disconnect()
      scene.traverse((obj) => {
        if (obj instanceof THREE.Mesh) {
          obj.geometry.dispose()
          if (Array.isArray(obj.material)) {
            obj.material.forEach((m) => m.dispose())
          } else {
            obj.material.dispose()
          }
        }
      })
      if (renderer) {
        renderer.dispose()
        if (renderer.domElement.parentNode === container) {
          container.removeChild(renderer.domElement)
        }
      }
    }
  }, [variant, reducedMotion, webglReady])

  if (!webglReady) {
    return <StaticSceneFallback className={className} />
  }

  return (
    <div
      ref={containerRef}
      aria-hidden="true"
      data-three-scene={variant}
      className={`relative overflow-hidden ${className}`}
    />
  )
}

const LazyCanvas = lazy(() => Promise.resolve({ default: GovernanceSceneCanvas }))

export function LazyGovernanceScene({
  variant = 'governance',
  className = '',
}: GovernanceSceneProps) {
  return (
    <Suspense fallback={<StaticSceneFallback className={className} />}>
      <LazyCanvas variant={variant} className={className} />
    </Suspense>
  )
}
