import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { RoutesDetails } from "./RoutesDetails"

vi.mock("@/components/map", async () => {
  const actual =
    await vi.importActual<typeof import("@/components/map")>("@/components/map")
  return {
    ...actual,
    MapView: ({ selectedRouteId }: { selectedRouteId?: string | null }) => (
      <div data-testid={`mock-map-${selectedRouteId ?? "none"}`} />
    ),
  }
})

function route(overrides: Partial<api.RouteSummary>): api.RouteSummary {
  return {
    route_id: "job1-nature-1",
    code: "OL-NAT-10A",
    title: "Kolem Bystrice 10 km",
    user_title: null,
    display_title: "Kolem Bystrice 10 km",
    landmarks: ["Bystrice"],
    job_id: "job1",
    profile: "nature",
    length_km: 10.2,
    start_label: "Olomouc",
    start_lat: 49.5938,
    start_lon: 17.2509,
    created_at: "2026-11-20T08:00:00+00:00",
    status: "proposed",
    chosen_at: null,
    gpx_filename: "kolem-bystrice.gpx",
    gpx_url: "/api/routes/job1-nature-1.gpx",
    gpx_available: true,
    ...overrides,
  }
}

function renderRoutesDetails() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/?trasy=1"]}>
        <Routes>
          <Route path="/" element={<RoutesDetails />} />
          <Route path="/upload" element={<div>Upload Page</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("RoutesDetails", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.spyOn(api, "fetchJobRoutes").mockResolvedValue({
      type: "FeatureCollection",
      features: [],
    })
  })

  afterEach(() => {
    cleanup()
  })

  it("shows the waiting banner, the status chips and an upload link for chosen routes", async () => {
    vi.spyOn(api, "fetchRoutes").mockResolvedValue([
      route({ route_id: "job1-nature-1", status: "chosen" }),
      route({
        route_id: "job1-mixed-2",
        code: "OL-MIX-12B",
        display_title: "Podél řeky 12 km",
        profile: "mixed",
        status: "chosen",
      }),
      route({
        route_id: "job1-far-3",
        code: "OL-FAR-15C",
        profile: "far",
        status: "learned",
      }),
    ])

    renderRoutesDetails()

    expect(
      await screen.findByText("Čeká na záznam: 2 trasy"),
    ).toBeInTheDocument()
    // The status chip sits on the card; the same words also label a filter button.
    expect(screen.getByTestId("route-card-job1-nature-1")).toHaveTextContent(
      "K běhu",
    )
    expect(screen.getByTestId("route-card-job1-mixed-2")).toHaveTextContent(
      "K běhu",
    )
    expect(screen.getByTestId("route-card-job1-far-3")).toHaveTextContent(
      "Poučeno",
    )

    const uploadLinks = screen
      .getAllByRole("link", { name: /nahrát běh/i })
      .map((link) => link.getAttribute("href"))
    expect(uploadLinks).toContain("/upload?route=job1-nature-1")
    expect(uploadLinks).toContain("/upload?route=job1-mixed-2")
    // The learned route is done, so it offers no upload.
    expect(uploadLinks).not.toContain("/upload?route=job1-far-3")
  })

  it("filters the cards by status", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchRoutes").mockResolvedValue([
      route({ route_id: "job1-nature-1", status: "proposed" }),
      route({
        route_id: "job1-mixed-2",
        display_title: "Podél řeky 12 km",
        status: "learned",
      }),
    ])

    renderRoutesDetails()

    expect(
      await screen.findByTestId("route-card-job1-nature-1"),
    ).toBeInTheDocument()
    expect(screen.getByTestId("route-card-job1-mixed-2")).toBeInTheDocument()

    expect(
      screen.queryByRole("button", { name: /K běhu/ }),
    ).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Poučeno 1" }))

    await waitFor(() => {
      expect(
        screen.queryByTestId("route-card-job1-nature-1"),
      ).not.toBeInTheDocument()
    })
    expect(screen.getByTestId("route-card-job1-mixed-2")).toBeInTheDocument()
  })

  it("shows the ascent on a card only when the job's loop has it", async () => {
    const line = (id: string, ascent?: number): api.RouteFeature => ({
      type: "Feature",
      geometry: {
        type: "LineString",
        coordinates: [
          [17.25, 49.59],
          [17.26, 49.6],
        ],
      },
      properties: {
        id,
        profile: "nature",
        length_km: 10.2,
        green_pct: 50,
        unpaved_pct: 20,
        max_dist_km: 3,
        overlap_pct: 2,
        hotspots_used: 0,
        landmarks: [],
        ...(ascent === undefined ? {} : { ascent_m: ascent }),
      },
    })
    vi.spyOn(api, "fetchJobRoutes").mockResolvedValue({
      type: "FeatureCollection",
      features: [line("job1-nature-1", 123.4), line("job1-mixed-2")],
    })
    vi.spyOn(api, "fetchRoutes").mockResolvedValue([
      route({ route_id: "job1-nature-1" }),
      route({
        route_id: "job1-mixed-2",
        display_title: "Podél řeky 12 km",
        profile: "mixed",
      }),
    ])

    renderRoutesDetails()

    expect(await screen.findByText("Stoupání 123 m")).toBeInTheDocument()
    expect(screen.getByTestId("route-card-job1-nature-1")).toHaveTextContent(
      "Stoupání 123 m",
    )
    expect(screen.getByTestId("route-card-job1-mixed-2")).not.toHaveTextContent(
      "Stoupání",
    )
  })

  it("stays closed and fetches nothing without ?trasy=1", async () => {
    const spy = vi.spyOn(api, "fetchRoutes").mockResolvedValue([])
    const client = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <RoutesDetails />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.getByText("Dřívější trasy")).toBeInTheDocument()
    expect(
      screen.getByRole("button", { name: /Dřívější trasy/ }),
    ).toHaveAttribute("aria-expanded", "false")
    expect(spy).not.toHaveBeenCalled()
  })

  it("shows no banner and an empty state without any routes", async () => {
    vi.spyOn(api, "fetchRoutes").mockResolvedValue([])
    renderRoutesDetails()

    expect(await screen.findByText("Zatím tu nic není")).toBeInTheDocument()
    expect(screen.queryByText(/čeká na záznam/i)).not.toBeInTheDocument()
  })
})
