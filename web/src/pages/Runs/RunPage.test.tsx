import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen, waitFor, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { RunPage } from "./index"

vi.mock("@/components/map", async () => {
  const actual = await vi.importActual<typeof import("@/components/map")>("@/components/map")
  return {
    ...actual,
    OverlayMap: ({
      markers = [],
      onMapClick,
    }: {
      markers?: unknown[]
      onMapClick?: (coord: { lat: number; lon: number }) => void
    }) => (
      <div data-testid="mock-overlay-map">
        {markers.length} značek
        {onMapClick ? (
          <button type="button" onClick={() => onMapClick({ lat: 49.595, lon: 17.255 })}>
            Klik do mapy
          </button>
        ) : null}
      </div>
    ),
  }
})

vi.mock("sonner", async () => {
  const actual = await vi.importActual<typeof import("sonner")>("sonner")
  return {
    ...actual,
    toast: { success: vi.fn(), error: vi.fn(), info: vi.fn() },
  }
})

const ROUTE = {
  route_id: "job1-nature-1",
  code: "OL-NAT-10A",
  title: "Kolem Bystrice 10 km",
  user_title: null,
  display_title: "Kolem Bystrice 10 km",
  landmarks: [],
  job_id: "job1",
  profile: "nature",
  length_km: 10.2,
  start_label: "Olomouc",
  start_lat: 49.5938,
  start_lon: 17.2509,
  created_at: "2026-11-20T08:00:00+00:00",
  status: "ran",
  chosen_at: null,
  gpx_filename: "kolem.gpx",
  gpx_url: "/api/routes/job1-nature-1.gpx",
  gpx_available: true,
} as api.RouteSummary

function event(overrides: Partial<api.RunEvent>): api.RunEvent {
  return {
    id: 1,
    kind: "stop",
    lat: 49.59,
    lon: 17.25,
    t_s: 600,
    magnitude: 42,
    extra: {},
    confirmed: false,
    label: null,
    permanence: null,
    ...overrides,
  }
}

const LINE = {
  type: "Feature",
  properties: {},
  geometry: {
    type: "LineString",
    coordinates: [
      [17.25, 49.59],
      [17.26, 49.6],
    ],
  },
}

function run(overrides: Partial<api.RunDetail> = {}): api.RunDetail {
  return {
    id: "run1",
    created_at: "2026-11-22T08:00:00+00:00",
    started_at: "2026-11-22T07:30:00+00:00",
    filename: "export.zip",
    route_id: "job1-nature-1",
    state: "done",
    events_count: 2,
    metrics: {
      distance_km: 10.9,
      duration_s: 3600,
      moving_time_s: 3400,
      stopped_time_s: 120,
      stops_count: 3,
      time_lost_s: 200,
      plan_followed_pct: 87.4,
      extra_km: 0.8,
    },
    events: [event({ id: 1 }), event({ id: 2, kind: "detour", magnitude: 150 })],
    plan: LINE,
    actual: LINE,
    matched: null,
    can_mark: true,
    ...overrides,
  }
}

function renderRun(runId = "run1") {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[`/runs/${runId}`]}>
        <Routes>
          <Route path="/runs/:runId" element={<RunPage />} />
          <Route path="/routes" element={<div>Routes Page</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("RunPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.spyOn(api, "fetchRoutes").mockResolvedValue([ROUTE])
  })

  afterEach(() => {
    cleanup()
  })

  it("compares the plan with the run", async () => {
    vi.spyOn(api, "fetchRun").mockResolvedValue(run())
    renderRun()

    expect(await screen.findByRole("heading", { name: "Kolem Bystrice 10 km" })).toBeInTheDocument()
    const summary = screen.getByTestId("run-summary")
    expect(within(summary).getByText("10,9 km")).toBeInTheDocument()
    expect(within(summary).getByText("plán 10,2 km")).toBeInTheDocument()
    expect(within(summary).getByText("87 %")).toBeInTheDocument()
    expect(within(summary).getByText("0,8 km")).toBeInTheDocument()
    expect(within(summary).getByText("56:40")).toBeInTheDocument()
    expect(within(summary).getByText("2:00")).toBeInTheDocument()
    expect(within(summary).getByText("3:20")).toBeInTheDocument()
    expect(screen.getByTestId("mock-overlay-map")).toHaveTextContent("2 značek")
    expect(screen.getByTestId("run-event-1")).toBeInTheDocument()
    expect(screen.getByTestId("run-event-2")).toBeInTheDocument()
  })

  it("leaves out the plan cards for a run without a plan", async () => {
    vi.spyOn(api, "fetchRun").mockResolvedValue(
      run({
        route_id: null,
        plan: null,
        metrics: {
          distance_km: 5,
          duration_s: 1800,
          plan_followed_pct: null,
          extra_km: null,
        },
        events: [],
      }),
    )
    renderRun()

    expect(await screen.findByRole("heading", { name: "Běh bez plánu" })).toBeInTheDocument()
    expect(screen.queryByText("Dodrženo plánu")).not.toBeInTheDocument()
    expect(screen.queryByText("Kilometry navíc")).not.toBeInTheDocument()
    expect(screen.getByText(/nic, na co by se bylo potřeba ptát/)).toBeInTheDocument()
  })

  it("saves the changed answers and then the learning", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchRun").mockResolvedValue(run())
    const updateSpy = vi.spyOn(api, "updateRunEvent").mockResolvedValue(run())
    const learnSpy = vi.spyOn(api, "learnRun").mockResolvedValue(run())
    renderRun()

    const first = await screen.findByTestId("run-event-1")
    await user.click(within(first).getByRole("button", { name: "Semafor nebo přechod" }))
    const second = screen.getByTestId("run-event-2")
    await user.click(within(second).getByRole("button", { name: "V pořádku" }))
    await user.click(screen.getByRole("button", { name: "Uložit poučení" }))

    await waitFor(() => {
      expect(learnSpy).toHaveBeenCalledWith("run1")
    })
    expect(updateSpy).toHaveBeenCalledTimes(2)
    expect(updateSpy).toHaveBeenCalledWith("run1", 1, {
      label: "traffic_light",
      confirmed: true,
      permanence: "permanent",
    })
    expect(updateSpy).toHaveBeenCalledWith("run1", 2, {
      label: "ignore",
      confirmed: true,
      permanence: null,
    })
  })

  it("analyses the run again on request", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchRun").mockResolvedValue(run())
    const spy = vi.spyOn(api, "reanalyseRun").mockResolvedValue(undefined)
    renderRun()

    await user.click(await screen.findByRole("button", { name: "Přepočítat záznam" }))
    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith("run1")
    })
  })

  it("marks an answer kept from an earlier analysis", async () => {
    vi.spyOn(api, "fetchRun").mockResolvedValue(
      run({
        events: [
          event({
            id: 7,
            label: "level_crossing",
            confirmed: true,
            extra: { kept_from_earlier: true },
          }),
        ],
      }),
    )
    renderRun()

    expect(await screen.findByText(/Z dřívějšího rozboru/)).toBeInTheDocument()
  })

  it("rates the run with stars and takes the rating back", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchRun").mockResolvedValue(run({ rating: 4 }))
    const spy = vi.spyOn(api, "rateRun").mockResolvedValue(run({ rating: 2 }))
    renderRun()

    const stars = await screen.findByRole("group", {
      name: "Jak se ti běželo?",
    })
    expect(within(stars).getByRole("button", { name: "4 z 5" })).toHaveAttribute(
      "aria-pressed",
      "true",
    )
    await user.click(within(stars).getByRole("button", { name: "2 z 5" }))
    await waitFor(() => {
      expect(within(stars).getByRole("button", { name: "2 z 5" })).toHaveAttribute(
        "aria-pressed",
        "true",
      )
    })
    expect(spy).toHaveBeenCalledWith("run1", 2)
    await user.click(within(stars).getByRole("button", { name: "2 z 5" }))
    await waitFor(() => {
      expect(spy).toHaveBeenLastCalledWith("run1", null)
    })
  })

  it("marks a place on the map and deletes the mark again", async () => {
    const user = userEvent.setup()
    const mark = event({ id: 9, kind: "mark", magnitude: 0, label: "liked", confirmed: true })
    vi.spyOn(api, "fetchRun").mockResolvedValue(run())
    const markSpy = vi
      .spyOn(api, "markRunPlace")
      .mockResolvedValue(run({ events: [event({ id: 1 }), mark] }))
    const deleteSpy = vi.spyOn(api, "deleteRunMark").mockResolvedValue(run())
    renderRun()

    const tools = await screen.findByRole("group", { name: "Označit místo:" })
    expect(screen.queryByRole("button", { name: "Klik do mapy" })).not.toBeInTheDocument()
    await user.click(within(tools).getByRole("button", { name: "Líbilo se mi tu" }))
    expect(screen.getByText("Teď klikni do mapy na místo na své trase.")).toBeInTheDocument()
    await user.click(await screen.findByRole("button", { name: "Klik do mapy" }))

    await waitFor(() => {
      expect(markSpy).toHaveBeenCalledWith("run1", { lat: 49.595, lon: 17.255, label: "liked" })
    })
    const item = await screen.findByTestId("run-event-9")
    expect(within(item).getByText("Tvoje značka")).toBeInTheDocument()
    expect(within(item).getByRole("button", { name: "Líbilo se mi tu" })).toHaveAttribute(
      "aria-pressed",
      "true",
    )
    expect(screen.queryByRole("button", { name: "Klik do mapy" })).not.toBeInTheDocument()

    await user.click(within(item).getByRole("button", { name: "Smazat značku" }))
    await waitFor(() => {
      expect(deleteSpy).toHaveBeenCalledWith("run1", 9)
    })
    await waitFor(() => {
      expect(screen.queryByTestId("run-event-9")).not.toBeInTheDocument()
    })
  })

  it("asks for a re-analysis before places can be marked on an old run", async () => {
    vi.spyOn(api, "fetchRun").mockResolvedValue(run({ can_mark: false }))
    renderRun()

    expect(
      await screen.findByText("Místa na mapě označíš po přepočtu záznamu (tlačítko dole)."),
    ).toBeInTheDocument()
    expect(screen.queryByRole("group", { name: "Označit místo:" })).not.toBeInTheDocument()
  })

  it("says so when the run does not exist", async () => {
    vi.spyOn(api, "fetchRun").mockRejectedValue(new api.ApiError(404, "Nenalezeno"))
    renderRun("nope")

    expect(await screen.findByRole("alert")).toHaveTextContent("Tenhle běh neexistuje")
  })
})
