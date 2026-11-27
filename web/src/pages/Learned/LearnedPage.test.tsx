import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { useUiStore } from "@/stores/ui"
import { LearnedPage } from "./index"

vi.mock("@/components/map", async () => {
  const actual = await vi.importActual<typeof import("@/components/map")>("@/components/map")
  return {
    ...actual,
    OverlayMap: ({ markers = [] }: { markers?: unknown[] }) => (
      <div data-testid="mock-overlay-map">{markers.length} značek</div>
    ),
  }
})

function item(overrides: Partial<api.LearnedItem>): api.LearnedItem {
  return {
    id: "stop:2",
    kind: "stop",
    label: "traffic_light",
    lat: 49.5938,
    lon: 17.2509,
    strength: 0.8,
    runs: 3,
    last_seen: "2026-11-20T08:00:00+00:00",
    disabled: false,
    seconds: 35,
    events_count: 3,
    ...overrides,
  }
}

function renderLearned() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <LearnedPage />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("LearnedPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    useUiStore.setState({ useLearning: true })
    vi.spyOn(api, "fetchLearningReport").mockResolvedValue({
      level: "early",
      runs: 1,
      headline: "Učí se z 1 běhu a drží si 1 místo.",
      avoid: ["semafory a přechody, kde se čeká: 1 místo"],
      prefer: [],
      switched_off: 0,
      next_step: "Plánování bude spolehlivější po 3 bězích.",
    })
  })

  it("explains in sentences what the app avoids and what to do next", async () => {
    vi.spyOn(api, "fetchLearned").mockResolvedValue([item({})])
    renderLearned()
    const card = await screen.findByTestId("learning-report")
    expect(within(card).getByText("Učí se z 1 běhu a drží si 1 místo.")).toBeInTheDocument()
    expect(within(card).getByText(/semafory a přechody/)).toBeInTheDocument()
    expect(within(card).getByText(/po 3 bězích/)).toBeInTheDocument()
  })

  afterEach(() => {
    cleanup()
  })

  it("shows an empty state before anything was learned", async () => {
    vi.spyOn(api, "fetchLearned").mockResolvedValue([])
    renderLearned()

    expect(await screen.findByText("Zatím se nic nenaučilo")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Nahrát běh" })).toHaveAttribute("href", "/upload")
    expect(screen.queryByRole("table")).not.toBeInTheDocument()
  })

  it("lists what was learned and switches or deletes a single item", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchLearned").mockResolvedValue([
      item({}),
      item({ id: "blocked:5-6", kind: "blocked", label: "blocked", seconds: null, runs: 2 }),
    ])
    const enabledSpy = vi.spyOn(api, "setLearnedEnabled").mockResolvedValue(item({ disabled: true }))
    const deleteSpy = vi.spyOn(api, "deleteLearned").mockResolvedValue()
    renderLearned()

    const stopRow = await screen.findByTestId("learned-row-stop:2")
    expect(within(stopRow).getByText("Zastavení · 35 s")).toBeInTheDocument()
    expect(within(stopRow).getByText("80 %")).toBeInTheDocument()
    expect(screen.getByTestId("mock-overlay-map")).toHaveTextContent("2 značek")

    await user.click(within(stopRow).getByRole("button", { name: "Vypnout" }))
    await waitFor(() => {
      expect(enabledSpy).toHaveBeenCalledWith("stop:2", false)
    })

    await user.click(
      within(screen.getByTestId("learned-row-blocked:5-6")).getByRole("button", { name: "Smazat" }),
    )
    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith("blocked:5-6")
    })
  })

  it("offers to switch a disabled item back on", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchLearned").mockResolvedValue([item({ disabled: true })])
    const enabledSpy = vi.spyOn(api, "setLearnedEnabled").mockResolvedValue(item({}))
    renderLearned()

    await user.click(await screen.findByRole("button", { name: "Zapnout" }))
    await waitFor(() => {
      expect(enabledSpy).toHaveBeenCalledWith("stop:2", true)
    })
  })

  it("keeps the general switch and explains it", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchLearned").mockResolvedValue([])
    renderLearned()

    expect(
      await screen.findByText(
        "Aplikace se vyhne místům, kde jsi opakovaně stál, nebo ses tomu vyhnul. Vypni, když chceš trasu bez minulých zkušeností.",
      ),
    ).toBeInTheDocument()
    const toggle = screen.getByRole("switch", { name: "Zohlednit moje běhy při hledání" })
    expect(toggle).toBeChecked()
    await user.click(toggle)
    expect(useUiStore.getState().useLearning).toBe(false)
  })
})
