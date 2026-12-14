import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router"
import { beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { useUiStore } from "@/stores/ui"
import { howItWorksStep } from "@/lib/howItWorks"
import { HowItWorksStrip } from "./HowItWorksStrip"

function route(status: api.RouteStatus, id = "job1-nature-1"): api.RouteSummary {
  return {
    route_id: id,
    code: "AA-NAT-10A",
    title: "Okruh 10 km",
    user_title: null,
    display_title: "Okruh 10 km",
    landmarks: [],
    job_id: "job1",
    profile: "nature",
    length_km: 10,
    start_label: "Start",
    start_lat: 0,
    start_lon: 0,
    created_at: "2026-11-20T08:00:00+00:00",
    status,
    chosen_at: null,
    gpx_filename: "trasa.gpx",
    gpx_url: "/api/routes/job1-nature-1.gpx",
    gpx_available: true,
  }
}

const RUN: api.RunSummary = {
  id: "run1",
  created_at: "2026-11-22T08:00:00+00:00",
  filename: "zaznam.zip",
  route_id: "job1-nature-1",
  state: "done",
  events_count: 0,
}

function renderStrip() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <HowItWorksStrip />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function mockData(routes: api.RouteSummary[], runs: api.RunSummary[]) {
  vi.spyOn(api, "fetchRoutes").mockResolvedValue(routes)
  vi.spyOn(api, "fetchRuns").mockResolvedValue(runs)
}

/** Let the health answer arrive and the strip decide. */
async function settle(spy: { mock: { calls: unknown[] } }) {
  await waitFor(() => expect(spy.mock.calls.length).toBeGreaterThan(0))
  await new Promise((resolve) => setTimeout(resolve, 0))
}

async function currentStep(): Promise<string | null> {
  const strip = await screen.findByRole("region", { name: "Jak to funguje" })
  return strip.querySelector('[aria-current="step"]')?.getAttribute("data-testid") ?? null
}

describe("HowItWorksStrip", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    localStorage.clear()
    useUiStore.setState(useUiStore.getInitialState(), true)
    vi.spyOn(api, "fetchHealth").mockResolvedValue({
      status: "ok",
      public: false,
      llm: false,
      ai_review: false,
    })
  })

  it("derives the step from routes and runs", () => {
    expect(howItWorksStep([], [])).toBe(1)
    expect(howItWorksStep([route("proposed")], [])).toBe(2)
    expect(howItWorksStep([route("proposed"), route("chosen", "b")], [])).toBe(3)
    expect(howItWorksStep([route("chosen")], [RUN])).toBe(4)
    expect(howItWorksStep([route("learned")], [])).toBe(4)
  })

  it("highlights step 1 without any route", async () => {
    mockData([], [])
    renderStrip()
    expect(await currentStep()).toBe("how-step-1")
    expect(screen.getByText("Teď jsi tady")).toBeInTheDocument()
  })

  it("highlights step 3 for a chosen route without a run", async () => {
    mockData([route("chosen")], [])
    renderStrip()
    expect(await currentStep()).toBe("how-step-3")
  })

  it("highlights step 4 for a route with a run", async () => {
    mockData([route("ran")], [RUN])
    renderStrip()
    expect(await currentStep()).toBe("how-step-4")
  })

  it("stays hidden after dismissal, also after a re-render", async () => {
    const user = userEvent.setup()
    mockData([], [])
    const first = renderStrip()
    await user.click(await screen.findByRole("button", { name: "Rozumím, skrýt" }))
    expect(screen.queryByRole("region", { name: "Jak to funguje" })).not.toBeInTheDocument()
    first.unmount()

    const saved = localStorage.getItem("garmin-routes-ui-v2") ?? "{}"
    const persisted = JSON.parse(saved) as { state?: Record<string, unknown> }
    expect(persisted.state?.howItWorksDismissed).toBe(true)

    // A fresh start of the app: the store comes back from localStorage.
    useUiStore.setState(useUiStore.getInitialState(), true)
    localStorage.setItem("garmin-routes-ui-v2", saved)
    await useUiStore.persist.rehydrate()
    expect(useUiStore.getState().howItWorksDismissed).toBe(true)

    renderStrip()
    await new Promise((resolve) => setTimeout(resolve, 0))
    expect(screen.queryByRole("region", { name: "Jak to funguje" })).not.toBeInTheDocument()
  })

  it("asks for nothing in public mode", async () => {
    const healthSpy = vi.spyOn(api, "fetchHealth").mockResolvedValue({
      status: "ok",
      public: true,
      llm: false,
      ai_review: false,
    })
    const routesSpy = vi.spyOn(api, "fetchRoutes").mockResolvedValue([])
    renderStrip()
    await settle(healthSpy)
    expect(routesSpy).not.toHaveBeenCalled()
    expect(screen.queryByRole("region", { name: "Jak to funguje" })).not.toBeInTheDocument()
  })
})
