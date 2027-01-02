import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, renderHook } from "@testing-library/react"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { fetchJobStatus, type JobStatus } from "@/lib/api"
import { fakeEventSource, type FakeEventSource } from "web-kit/test/fakeEventSource.ts"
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

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>
}

const RUNNING: JobStatus = {
  state: "running",
  phase: "routing",
  progress: 0.6,
  message: "Hledám okruhy",
  error: null,
}

const wait = (ms: number) => act(async () => void (await vi.advanceTimersByTimeAsync(ms)))

describe("useJobProgress", () => {
  let streams: FakeEventSource[]

  beforeEach(() => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    vi.mocked(fetchJobStatus).mockClear()
    streams = fakeEventSource()
  })
  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
  })

  it("listens again after the event stream breaks while the job still runs", async () => {
    renderHook(() => useJobProgress("job1"), { wrapper })
    await wait(10)
    expect(streams).toHaveLength(1)
    expect(streams[0].url).toBe("/api/jobs/job1/events")
    await vi.waitFor(() => expect(fetchJobStatus).toHaveBeenCalledTimes(1), { timeout: 10_000 })

    act(() => streams[0].fail())
    await wait(10)
    expect(streams[0].closed).toBe(true)
    await vi.waitFor(() => expect(fetchJobStatus).toHaveBeenCalledTimes(2), { timeout: 10_000 })

    await wait(RECONNECT_DELAY_MS)
    expect(streams).toHaveLength(2)

    // The pause stays the same for the next drop.
    act(() => streams[1].fail())
    await wait(RECONNECT_DELAY_MS + 10)
    expect(streams).toHaveLength(3)
    expect(streams[2].closed).toBe(false)
  })

  it("shows the streamed status, skips a broken event and closes once the job is done", async () => {
    const { result } = renderHook(() => useJobProgress("job1"), { wrapper })
    await wait(10)

    act(() => streams[0].emit("status", RUNNING))
    await wait(10)
    expect(result.current.status?.progress).toBe(0.6)

    act(() => streams[0].emit("status", { nonsense: true }))
    await wait(10)
    expect(result.current.status?.progress).toBe(0.6)

    act(() => streams[0].emit("status", { ...RUNNING, state: "done", progress: 1 }))
    await wait(RECONNECT_DELAY_MS + 10)
    expect(result.current.status?.state).toBe("done")
    expect(streams).toHaveLength(1)
    expect(streams[0].closed).toBe(true)
  })
})
