import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { DataPage } from "./index"

function renderDataPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <DataPage />
    </QueryClientProvider>,
  )
}

describe("DataPage", () => {
  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it("renders empty state when there are no country caches", async () => {
    vi.spyOn(api, "fetchDataStatus").mockResolvedValue({ countries: [] })

    renderDataPage()

    expect(await screen.findByText("Zatím tu nejsou žádná mapová data")).toBeInTheDocument()
  })

  it("renders country cards with Czech states, size, and date", async () => {
    vi.spyOn(api, "fetchDataStatus").mockResolvedValue({
      countries: [
        {
          country: "cz",
          exists: true,
          size_bytes: 996_147_200,
          built_at: "2026-10-01T10:00:00Z",
          state: "ready",
          message: null,
        },
        {
          country: "sk",
          exists: false,
          size_bytes: 0,
          built_at: null,
          state: "missing",
          message: null,
        },
        {
          country: "at",
          exists: false,
          size_bytes: 1_048_576,
          built_at: null,
          state: "building",
          message: "Stahování...",
        },
        {
          country: "de",
          exists: false,
          size_bytes: 0,
          built_at: null,
          state: "error",
          message: "Chyba sítě",
        },
      ],
    })

    renderDataPage()

    expect(await screen.findByText("Připraveno")).toBeInTheDocument()
    expect(screen.getByText("Chybí")).toBeInTheDocument()
    expect(screen.getByText("Stahuje se")).toBeInTheDocument()
    expect(screen.getByText("Chyba")).toBeInTheDocument()
    expect(screen.getByText("950.0 MB")).toBeInTheDocument()
    expect(screen.getByText("Chyba sítě")).toBeInTheDocument()
  })

  it("warns when a ready map is older than 90 days", async () => {
    const built = (daysAgo: number) => new Date(Date.now() - daysAgo * 86_400_000).toISOString()
    vi.spyOn(api, "fetchDataStatus").mockResolvedValue({
      countries: [
        { country: "cz", exists: true, size_bytes: 1, built_at: built(200), state: "ready" },
        { country: "sk", exists: true, size_bytes: 1, built_at: built(10), state: "ready" },
      ],
    })

    renderDataPage()

    expect(await screen.findByText(/Mapa je stará 200 dní/)).toBeInTheDocument()
    expect(screen.getAllByText(/Mapa je stará/)).toHaveLength(1)
  })

  it("opens 20-minute confirmation dialog on refresh and triggers build on confirm", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchDataStatus").mockResolvedValue({
      countries: [
        {
          country: "cz",
          exists: true,
          size_bytes: 996_147_200,
          built_at: "2026-10-01T10:00:00Z",
          state: "ready",
          message: null,
        },
      ],
    })
    const buildSpy = vi.spyOn(api, "triggerDataBuild").mockResolvedValue({
      country: "cz",
      state: "building",
      started: true,
      message: "Started",
    })

    renderDataPage()

    await user.click(await screen.findByRole("button", { name: /obnovit data/i }))
    const dialog = await screen.findByRole("dialog")
    expect(within(dialog).getByText(/zhruba 20 minut/i)).toBeInTheDocument()

    await user.click(within(dialog).getByRole("button", { name: /zrušit/i }))
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(buildSpy).not.toHaveBeenCalled()

    await user.click(screen.getByRole("button", { name: /obnovit data/i }))
    const confirmDialog = await screen.findByRole("dialog")
    await user.click(within(confirmDialog).getByRole("button", { name: /obnovit data/i }))

    await waitFor(() => {
      expect(buildSpy).toHaveBeenCalledWith({ country: "cz" })
    })
  })

  it("polls /api/data/status every 5 s while a country is building", async () => {
    vi.useFakeTimers()
    const statusSpy = vi
      .spyOn(api, "fetchDataStatus")
      .mockResolvedValueOnce({
        countries: [
          {
            country: "cz",
            exists: false,
            size_bytes: 0,
            built_at: null,
            state: "building",
            message: null,
          },
        ],
      })
      .mockResolvedValueOnce({
        countries: [
          {
            country: "cz",
            exists: true,
            size_bytes: 996_147_200,
            built_at: "2026-10-01T10:20:00Z",
            state: "ready",
            message: null,
          },
        ],
      })

    renderDataPage()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(statusSpy).toHaveBeenCalledTimes(1)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(statusSpy).toHaveBeenCalledTimes(2)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(5000)
    })
    expect(statusSpy).toHaveBeenCalledTimes(2)
  })
})
