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
        <button type="button" onClick={() => onMapClick?.({ lat: 50.0755, lon: 14.4378 })}>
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
      basemap: "osm",
      theme: "system",
    })
  })

  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
  })

  it("disables submit button with explanation until start point is selected", () => {
    renderGeneratePage()

    expect(screen.getByText("1. Odkud poběžíš?")).toBeInTheDocument()
    expect(screen.getByText("2. Jak daleko?")).toBeInTheDocument()
    expect(screen.getByText("3. Jaký typ trasy?")).toBeInTheDocument()

    const submitButton = screen.getByRole("button", { name: /najít trasy/i })
    expect(submitButton).toBeDisabled()
    expect(screen.getByText(/nejprve vyber místo startu/i)).toBeInTheDocument()
  })

  it("submits address on Enter, auto-selects single result, and navigates on job creation", async () => {
    const user = userEvent.setup()
    const geocodeSpy = vi.spyOn(api, "geocodeAddress").mockResolvedValue([
      {
        label: "Olomouc, Czechia",
        lat: 49.5938,
        lon: 17.2509,
        country_code: "cz",
        approximate: false,
      },
    ])
    const statusSpy = vi.spyOn(api, "fetchDataStatus").mockResolvedValue({
      countries: [
        {
          country: "cz",
          exists: true,
          size_bytes: 950_000_000,
          built_at: "2026-10-01T10:00:00Z",
          state: "ready",
          message: null,
        },
      ],
    })
    const createJobSpy = vi.spyOn(api, "createJob").mockResolvedValue({ job_id: "job-abc" })

    renderGeneratePage()

    const searchInput = screen.getByLabelText(/adresa nebo místo startu/i)
    await user.type(searchInput, "Olomouc{enter}")

    expect(geocodeSpy).toHaveBeenCalledWith({ query: "Olomouc", country: null })
    expect(screen.getByTestId("mock-map-start")).toHaveTextContent("49.5938,17.2509")
    await waitFor(() => {
      expect(statusSpy).toHaveBeenCalled()
    })
    expect(await screen.findByText("Mapová data jsou připravená")).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: /^10 km$/i }))
    await user.click(screen.getByRole("button", { name: /mix/i }))
    expect(screen.getByRole("button", { name: "Je mi to jedno" })).toHaveAttribute(
      "aria-pressed",
      "true",
    )
    await user.click(screen.getByRole("button", { name: "Spíš kopce" }))
    expect(screen.getByRole("button", { name: "Spíš kopce" })).toHaveAttribute(
      "aria-pressed",
      "true",
    )

    expect(screen.queryByText(/pro přísnou šířku/i)).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Aspoň 2 m" }))
    expect(screen.getByRole("button", { name: "Aspoň 2 m" })).toHaveAttribute(
      "aria-pressed",
      "true",
    )
    expect(screen.getByText(/pro přísnou šířku/i)).toBeInTheDocument()
    await user.click(screen.getByRole("switch", { name: /vyhnout se trávě/i }))
    expect(screen.queryByText(/hledání může trvat/i)).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: "Plynulá" }))
    expect(screen.getByText(/hledání může trvat/i)).toBeInTheDocument()

    const submitButton = screen.getByRole("button", { name: /najít trasy/i })
    expect(submitButton).toBeEnabled()
    await user.click(submitButton)

    await waitFor(() => {
      expect(createJobSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          start: {
            lat: 49.5938,
            lon: 17.2509,
            label: "Olomouc, Czechia",
            country_code: "cz",
          },
          min_km: 9,
          max_km: 11,
          steps: 3,
          variants: 2,
          profiles: ["nature", "far"],
          terrain: "hilly",
          min_path_width_m: 2,
          avoid_soft_surfaces: true,
          straightness: 2,
        }),
      )
    })
    expect(await screen.findByText("Results Route")).toBeInTheDocument()
  })

  it("sends the planner's defaults for width, surface and turns when left untouched", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchDataStatus").mockResolvedValue({ countries: [] })
    const createJobSpy = vi.spyOn(api, "createJob").mockResolvedValue({ job_id: "job-def" })

    renderGeneratePage()

    expect(screen.getByRole("button", { name: "Jakékoliv" })).toHaveAttribute(
      "aria-pressed",
      "true",
    )
    expect(screen.getByRole("button", { name: "Méně zatáček" })).toHaveAttribute(
      "aria-pressed",
      "true",
    )
    expect(screen.getByRole("switch", { name: /vyhnout se trávě/i })).not.toBeChecked()

    await user.click(screen.getByRole("button", { name: /pick map point/i }))
    await user.click(screen.getByRole("button", { name: /najít trasy/i }))

    await waitFor(() => {
      expect(createJobSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          terrain: "any",
          min_path_width_m: 0,
          avoid_soft_surfaces: false,
          straightness: 1,
        }),
      )
    })
  })

  it("shows missing-data notice when selected country cache is missing", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "geocodeAddress").mockResolvedValue([
      {
        label: "Wien, Austria",
        lat: 48.2082,
        lon: 16.3738,
        country_code: "at",
        approximate: false,
      },
    ])
    vi.spyOn(api, "fetchDataStatus").mockResolvedValue({ countries: [] })

    renderGeneratePage()

    await user.type(screen.getByLabelText(/adresa nebo místo startu/i), "Wien")
    await user.click(screen.getByRole("button", { name: /^hledat$/i }))

    expect(
      await screen.findByText(
        /pro tuto zemi se musí jednorázově stáhnout mapa \(asi 950 MB, zhruba 20 minut\)/i,
      ),
    ).toBeInTheDocument()
  })

  it("shows friendly message when nothing is found and keeps advanced collapsed", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "geocodeAddress").mockResolvedValue([])

    renderGeneratePage()

    expect(screen.queryByLabelText(/země \(iso kód\)/i)).not.toBeInTheDocument()
    await user.click(screen.getByRole("button", { name: /pokročilé/i }))
    expect(screen.getByLabelText(/země \(iso kód\)/i)).toBeInTheDocument()

    await user.type(screen.getByLabelText(/adresa nebo místo startu/i), "NeexistujeXYZ")
    await user.click(screen.getByRole("button", { name: /^hledat$/i }))

    expect(await screen.findByText(/nic jsme nenašli/i)).toBeInTheDocument()
  })

  it("allows picking start point by clicking the map", async () => {
    const user = userEvent.setup()
    renderGeneratePage()

    await user.click(screen.getByRole("button", { name: /pick map point/i }))
    expect(screen.getByTestId("mock-map-start")).toHaveTextContent("50.0755,14.4378")
    expect(screen.getByRole("button", { name: /najít trasy/i })).toBeEnabled()
  })
})
