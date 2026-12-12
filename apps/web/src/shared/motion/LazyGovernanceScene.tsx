import { lazy, Suspense } from 'react'
import type { SceneVariant } from './GovernanceSceneCanvas'

const LazyCanvas = lazy(() =>
  import('./GovernanceSceneCanvas').then((m) => ({ default: m.GovernanceSceneCanvas })),
)

export function LazyGovernanceScene({
  variant = 'governance',
  className = '',
}: {
  variant?: SceneVariant
  className?: string
}) {
  return (
    <Suspense
      fallback={
        <div
          aria-hidden="true"
          data-webgl-fallback="loading"
          className={`flex items-center justify-center ${className}`}
        />
      }
    >
      <LazyCanvas variant={variant} className={className} />
    </Suspense>
  )
}
