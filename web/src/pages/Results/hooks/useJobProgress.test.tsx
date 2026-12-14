import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, renderHook } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { RECONNECT_DELAY_MS, useJobProgress } from "./useJobProgress"

vi.mock("@/lib/api", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api")>()),
  fetchJobStatus: vi.fn(async () => ({
    state: "running",
    phase: "routing",
    progress: 0.4,
    message: "Hledám okruhy",
    error: null,
  })),
}))

class FakeEventSource {
  static made: FakeEventSource[] = []
  onmessage: ((event: MessageEvent<string>) => void) | null = null
  onerror: (() => void) | null = null
  closed = false
  url: string
  constructor(url: string) {
    this.url = url
    FakeEventSource.made.push(this)
  }
  addEventListener() {}
  close() {
    this.closed = true
  }
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

describe("useJobProgress", () => {
  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    FakeEventSource.made = []
    vi.stubGlobal("EventSource", FakeEventSource)
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it("listens again after the event stream breaks while the job still runs", async () => {
    renderHook(() => useJobProgress("job1"), { wrapper })
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10)
    })
    expect(FakeEventSource.made).toHaveLength(1)

    await act(async () => {
      FakeEventSource.made[0].onerror?.()
      await vi.advanceTimersByTimeAsync(RECONNECT_DELAY_MS + 10)
    })
    expect(FakeEventSource.made[0].closed).toBe(true)
    expect(FakeEventSource.made.length).toBeGreaterThanOrEqual(2)
    expect(FakeEventSource.made.at(-1)?.closed).toBe(false)
  })
})
