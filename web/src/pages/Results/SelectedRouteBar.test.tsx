import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter } from "react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { SelectedRouteBar } from "./components/SelectedRouteBar"

const ROUTE: api.RouteFeature = {
  type: "Feature",
  geometry: {
    type: "LineString",
    coordinates: [
      [17.25, 49.59],
      [17.26, 49.6],
    ],
  },
  properties: {
    id: "job1-nature-1",
    profile: "nature",
    length_km: 10.2,
    green_pct: 70,
    unpaved_pct: 40,
    max_dist_km: 3.1,
    overlap_pct: 5,
    hotspots_used: 1,
    landmarks: ["Bystrice"],
    code: "OL-NAT-10A",
    title: "Kolem Bystrice 10 km",
    expected_stop_s: 42,
    learned_items_used: 3,
  },
}

function renderBar(registryRoute?: api.RouteSummary, route: api.RouteFeature = ROUTE) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <SelectedRouteBar route={route} registryRoute={registryRoute} />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("SelectedRouteBar", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  afterEach(() => {
    cleanup()
  })

  it("shows the landmark title, the code and what was learned", () => {
    renderBar()
    expect(screen.getByText("Kolem Bystrice 10 km")).toBeInTheDocument()
    expect(screen.getByText("OL-NAT-10A")).toBeInTheDocument()
    expect(screen.getByText("Odhad zdržení na křižovatkách: 42 s")).toBeInTheDocument()
    expect(screen.getByText("Zohledněny 3 poznatky z dřívějších běhů")).toBeInTheDocument()
  })

  it("warns about small loops only when the loop has some", () => {
    renderBar()
    expect(screen.queryByText(/malá smyčka|malé smyčky/)).not.toBeInTheDocument()
    cleanup()
    renderBar(undefined, { ...ROUTE, properties: { ...ROUTE.properties, small_loops: 1 } })
    expect(
      screen.getByText("Pozor: na trase zůstala 1 malá smyčka (bez ní se okruh najít nepodařilo)"),
    ).toBeInTheDocument()
  })

  it("says which country a loop runs into", () => {
    renderBar()
    expect(screen.queryByText(/přes hranici/)).not.toBeInTheDocument()
    cleanup()
    renderBar(undefined, { ...ROUTE, properties: { ...ROUTE.properties, crosses_border: "HU" } })
    expect(
      screen.getByText("Vede přes hranici a zpět (Maďarsko). Vezmi si doklad totožnosti."),
    ).toBeInTheDocument()
  })

  it("leaves out the narrowest section and the turns when the loop has none", () => {
    renderBar()
    expect(screen.queryByText("Nejužší úsek")).not.toBeInTheDocument()
    expect(screen.queryByText("Zatáčky / km")).not.toBeInTheDocument()
  })

  it("shows the narrowest section, whether it is estimated, and the turns", () => {
    renderBar(undefined, {
      ...ROUTE,
      properties: {
        ...ROUTE.properties,
        narrowest_m: 1.5,
        width_estimated_pct: 80,
        turns_per_km: 2.34,
        sharp_turns_per_km: 0.4,
      },
    })
    expect(screen.getByText("Nejužší úsek").nextElementSibling).toHaveTextContent("1.5 m (odhad)")
    expect(screen.getByText("(odhad)")).toHaveAttribute("title")
    expect(screen.getByText("Zatáčky / km").nextElementSibling).toHaveTextContent(
      "2.3 (z toho ostrých 0.4)",
    )
  })

  it("hides the run button in public mode", async () => {
    vi.spyOn(api, "fetchHealth").mockResolvedValue({
      status: "ok",
      public: true,
      llm: false,
      ai_review: false,
    })
    renderBar()
    expect(screen.getByRole("button", { name: /poběžím/i })).toBeInTheDocument()
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: /poběžím/i })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole("link", { name: /stáhnout gpx/i })).toBeInTheDocument()
  })

  it("chooses the route and opens the three-step dialog", async () => {
    const user = userEvent.setup()
    const chooseSpy = vi.spyOn(api, "chooseRoute").mockResolvedValue({
      route: {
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
        status: "chosen",
        chosen_at: "2026-11-21T08:00:00+00:00",
        gpx_filename: "kolem.gpx",
        gpx_url: "/api/routes/job1-nature-1.gpx",
        gpx_available: true,
      },
      gpx_url: "/api/routes/job1-nature-1.gpx",
    })

    renderBar()
    await user.click(screen.getByRole("button", { name: /poběžím tuto trasu/i }))

    await waitFor(() => {
      expect(chooseSpy).toHaveBeenCalledWith("job1-nature-1")
    })
    expect(await screen.findByText("1. Pošli trasu do hodinek")).toBeInTheDocument()
    expect(screen.getByText("2. Běž")).toBeInTheDocument()
    expect(screen.getByText("3. Po doběhu nahraj záznam")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /nahrát běh/i })).toHaveAttribute(
      "href",
      "/upload?route=job1-nature-1",
    )
  })

  it("renames the route with the pencil", async () => {
    const user = userEvent.setup()
    const renameSpy = vi
      .spyOn(api, "renameRoute")
      .mockResolvedValue({} as unknown as api.RouteSummary)

    renderBar()
    await user.click(screen.getByRole("button", { name: /přejmenovat trasu/i }))
    const input = screen.getByLabelText("Vlastní název trasy")
    await user.clear(input)
    await user.type(input, "K rozhledně")
    await user.click(screen.getByRole("button", { name: "Uložit" }))

    await waitFor(() => {
      expect(renameSpy).toHaveBeenCalledWith("job1-nature-1", "K rozhledně")
    })
  })
})

describe("SelectedRouteBar with an AI verdict", () => {
  afterEach(() => cleanup())

  it("shows the score and the verdict of the selected loop", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    render(
      <QueryClientProvider client={client}>
        <MemoryRouter>
          <SelectedRouteBar
            route={ROUTE}
            aiVerdict={{
              route_id: ROUTE.properties.id,
              score: 7.5,
              scores: [8, 7],
              verdict: "Zelený okruh kolem řeky.",
              pros: [],
              cons: [],
            }}
          />
        </MemoryRouter>
      </QueryClientProvider>,
    )
    expect(screen.getByText("AI 7,5/10: Zelený okruh kolem řeky.")).toBeInTheDocument()
  })
})
