import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { getAccessToken, refreshSession, setAccessToken } from './api'

/** Minimal Web Locks stand-in: grants the same named lock strictly one holder at a time. */
function installSerialLocks(): void {
  let tail: Promise<unknown> = Promise.resolve()
  Object.defineProperty(navigator, 'locks', {
    configurable: true,
    value: {
      request: <T>(_name: string, task: () => Promise<T>): Promise<T> => {
        const run = tail.then(task, task)
        tail = run.catch(() => undefined)
        return run
      },
    },
  })
}

describe('refreshSession', () => {
  beforeEach(() => {
    setAccessToken(null)
  })
  afterEach(() => {
    vi.unstubAllGlobals()
    Reflect.deleteProperty(navigator, 'locks')
  })

  it('issues exactly one rotation for concurrent callers in one tab', async () => {
    installSerialLocks()
    const fetchMock = vi.fn(async () => Response.json({ access_token: 'tok-1' }))
    vi.stubGlobal('fetch', fetchMock)

    const results = await Promise.all([refreshSession(), refreshSession(), refreshSession()])

    expect(results).toEqual([true, true, true])
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(getAccessToken()).toBe('tok-1')
  })

  it('never overlaps rotations from different tabs (replay would revoke the session)', async () => {
    installSerialLocks()
    let inFlight = 0
    let maxInFlight = 0
    const fetchMock = vi.fn(async () => {
      inFlight += 1
      maxInFlight = Math.max(maxInFlight, inFlight)
      await new Promise((resolve) => setTimeout(resolve, 5))
      inFlight -= 1
      return Response.json({ access_token: 'tok' })
    })
    vi.stubGlobal('fetch', fetchMock)

    // A second tab is a separate module instance: model it with a fresh import.
    vi.resetModules()
    const tabB = await import('./api')
    await Promise.all([refreshSession(), tabB.refreshSession()])

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(maxInFlight).toBe(1)
  })

  it('clears the access token and reports failure when the server rejects the refresh', async () => {
    installSerialLocks()
    setAccessToken('stale')
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => new Response(null, { status: 401 })),
    )

    expect(await refreshSession()).toBe(false)
    expect(getAccessToken()).toBeNull()
  })

  it('falls back to per-tab single-flight when Web Locks are unavailable', async () => {
    const fetchMock = vi.fn(async () => Response.json({ access_token: 'tok-2' }))
    vi.stubGlobal('fetch', fetchMock)

    await Promise.all([refreshSession(), refreshSession()])

    expect(fetchMock).toHaveBeenCalledTimes(1)
  })
})
