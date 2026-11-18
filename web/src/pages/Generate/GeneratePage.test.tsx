import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { useUiStore } from "@/stores/ui"
import { GeneratePage } from "./index"

vi.mock("@/components/map", async () => {
  const actual = await vi.importActual<typeof import("@/components/map")>("@/components/map")
  return {
    ...actual,
    MapView: ({
      start,
      onMapClick,
    }: {
      start?: { lat: number; lon: number; label?: string | null } | null
      onMapClick?: (coord: { lat: number; lon: number }) => void
    }) => (
      <div>
        <div data-testid="mock-map-start">
          {start ? `${start.lat.toFixed(4)},${start.lon.toFixed(4)}` : "none"}
        </div>
        <button
          type="button"
          onClick={() => onMapClick?.({ lat: 50.0755, lon: 14.4378 })}
        >
          Pick Map Point
        </button>
      </div>
    ),
  }
})

function renderGeneratePage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  })
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route path="/" element={<GeneratePage />} />
          <Route path="/results/:jobId" element={<div>Results Route</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("GeneratePage", () => {
  beforeEach(() => {
    useUiStore.setState({
      selectedRouteId: null,
      visibleProfiles: ["nature", "mixed", "far"],
      basemap: "openfreemap",
      theme: "system",
    })
  })

  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
  })

  it("requires a start point before submitting", async () => {
    const user = userEvent.setup()
    renderGeneratePage()

    await user.click(screen.getByRole("button", { name: /generate loops/i }))
    expect(
      await screen.findByText(/search for a start address or click on the map/i),
    ).toBeInTheDocument()
  })

  it("searches address on submit, selects candidate, and navigates on job creation", async () => {
    const user = userEvent.setup()
    const geocodeSpy = vi.spyOn(api, "geocodeAddress").mockResolvedValue([
      {
        label: "Olomouc, Czechia",
        lat: 49.5938,
        lon: 17.2509,
        country_code: "cz",
      },
      {
        label: "Olomouc-Holice",
        lat: 49.57,
        lon: 17.28,
        country_code: "cz",
      },
    ])
    const createJobSpy = vi
      .spyOn(api, "createJob")
      .mockResolvedValue({ job_id: "job-abc" })

    renderGeneratePage()

    await user.type(screen.getByLabelText(/start location/i), "Olomouc")
    expect(geocodeSpy).not.toHaveBeenCalled()

    await user.click(screen.getByRole("button", { name: /^search$/i }))
    expect(geocodeSpy).toHaveBeenCalledWith({ query: "Olomouc", country: null })

    await user.click(await screen.findByText("Olomouc, Czechia"))
    expect(screen.getByTestId("mock-map-start")).toHaveTextContent("49.5938,17.2509")

    await user.click(screen.getByRole("button", { name: /generate loops/i }))
    await waitFor(() => {
      expect(createJobSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          start: {
            lat: 49.5938,
            lon: 17.2509,
            label: "Olomouc, Czechia",
            country_code: "cz",
          },
          min_km: 10,
          max_km: 15,
          steps: 3,
          variants: 2,
        }),
      )
    })
    expect(await screen.findByText("Results Route")).toBeInTheDocument()
  })

  it("allows picking start point by clicking the map", async () => {
    const user = userEvent.setup()
    renderGeneratePage()

    await user.click(screen.getByRole("button", { name: /pick map point/i }))
    expect(screen.getByTestId("mock-map-start")).toHaveTextContent("50.0755,14.4378")
  })
})
