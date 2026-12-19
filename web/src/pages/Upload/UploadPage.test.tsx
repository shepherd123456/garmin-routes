import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen, waitFor } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { hasAcceptedExtension } from "./files"
import { UploadPage } from "./index"

vi.mock("@/components/map", async () => {
  const actual = await vi.importActual<typeof import("@/components/map")>("@/components/map")
  return {
    ...actual,
    OverlayMap: ({ markers = [] }: { markers?: unknown[] }) => (
      <div data-testid="mock-overlay-map">{markers.length} značek</div>
    ),
  }
})

const ROUTE: api.RouteSummary = {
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
}

const CREATED: api.RunCreatedResponse = {
  run_id: "run1",
  candidates: [
    {
      route_id: "job1-nature-1",
      code: "OL-NAT-10A",
      title: "Kolem Bystrice 10 km",
      score: 0.91,
      suggested: true,
    },
    {
      route_id: "job1-mixed-2",
      code: "OL-MIX-12B",
      title: "Podél řeky 12 km",
      score: 0.4,
      suggested: false,
    },
  ],
  actual: {
    type: "Feature",
    properties: {},
    geometry: {
      type: "LineString",
      coordinates: [
        [17.25, 49.59],
        [17.26, 49.6],
      ],
    },
  },
}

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

function runDetail(events: api.RunEvent[]): api.RunDetail {
  return {
    id: "run1",
    created_at: "2026-11-22T08:00:00+00:00",
    filename: "export.zip",
    route_id: "job1-nature-1",
    state: "done",
    events_count: events.length,
    metrics: { distance_km: 10.4, duration_s: 3300 },
    events,
    plan: null,
    actual: null,
    matched: null,
    can_mark: true,
  }
}

const DONE: api.JobStatus = { state: "done", phase: "done", progress: 1, message: "Hotovo" }

function renderUpload(entry = "/upload") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[entry]}>
        <Routes>
          <Route path="/upload" element={<UploadPage />} />
          <Route path="/learned" element={<div>Learned Page</div>} />
          <Route path="/routes" element={<div>Routes Page</div>} />
          <Route path="/runs/:runId" element={<div>Run Page</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

function pick(file: File) {
  const user = userEvent.setup({ applyAccept: false })
  return user.upload(screen.getByLabelText("Soubor se záznamem běhu"), file)
}

const FIT = () => new File(["x"], "export.zip", { type: "application/zip" })

describe("UploadPage", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
    vi.spyOn(api, "fetchRoutes").mockResolvedValue([ROUTE])
    vi.spyOn(api, "fetchJobRoutes").mockResolvedValue({ type: "FeatureCollection", features: [] })
    vi.spyOn(api, "fetchRunStatus").mockResolvedValue(DONE)
    vi.spyOn(api, "learnRun").mockResolvedValue(runDetail([]))
  })

  afterEach(() => {
    cleanup()
  })

  it("accepts only the five Garmin file types", () => {
    for (const name of ["a.zip", "a.FIT", "a.fit.gz", "a.gpx", "a.tcx"]) {
      expect(hasAcceptedExtension(name)).toBe(true)
    }
    expect(hasAcceptedExtension("notes.txt")).toBe(false)
    expect(hasAcceptedExtension("photo.png")).toBe(false)
  })

  it("explains where to get the file and rejects another file type", async () => {
    const uploadSpy = vi.spyOn(api, "uploadRun")
    renderUpload()

    expect(
      screen.getByText("Co jsi dostal z Garminu? Přetáhni sem soubor, ZIP rozbalovat nemusíš."),
    ).toBeInTheDocument()
    expect(
      screen.getByRole("button", { name: "Jak ho získám? Návod krok za krokem" }),
    ).toBeInTheDocument()
    expect(
      screen.getByText("Hledej soubor, který končí na .zip nebo .fit, třeba 12345678901.zip"),
    ).toBeInTheDocument()

    await pick(new File(["x"], "notes.txt", { type: "text/plain" }))

    expect(await screen.findByRole("alert")).toHaveTextContent("Tenhle typ souboru neumím")
    expect(uploadSpy).not.toHaveBeenCalled()
  })

  it("opens the step-by-step guide in a dialog", async () => {
    const user = userEvent.setup()
    renderUpload()

    await user.click(screen.getByRole("button", { name: "Jak ho získám? Návod krok za krokem" }))

    const dialog = await screen.findByRole("dialog")
    expect(dialog).toHaveTextContent("Jak dostanu běh z hodinek do aplikace")
    expect(screen.getAllByTestId("guide-step")).toHaveLength(5)
    expect(screen.getByRole("link", { name: "Otevřít Garmin Connect" })).toHaveAttribute(
      "target",
      "_blank",
    )
    expect(screen.getByRole("link", { name: "Celý návod" })).toHaveAttribute("href", "/?navod=1")
  })

  it("explains a refused upload in plain words with a retry and the guide", async () => {
    vi.spyOn(api, "uploadRun").mockRejectedValue(
      new api.ApiError(413, "Soubor je větší než 20 MB.", { detail: "Soubor je větší než 20 MB." }),
    )
    renderUpload()

    await pick(FIT())

    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent("Soubor je větší než 20 MB.")
    expect(alert).toHaveTextContent("export do GPX")
    expect(alert).not.toHaveTextContent("413")
    expect(screen.getByRole("button", { name: "Zkusit znovu" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "Otevřít návod" })).toHaveAttribute("href", "/?navod=1")
  })

  it("says when the app cannot be reached", async () => {
    vi.spyOn(api, "uploadRun").mockRejectedValue(new TypeError("Failed to fetch"))
    renderUpload()

    await pick(FIT())

    expect(await screen.findByRole("alert")).toHaveTextContent("Nepodařilo se spojit s aplikací.")
    expect(screen.queryByText(/Failed to fetch/)).not.toBeInTheDocument()
  })

  it("shows what it recognised and sends the confirmed route", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    const confirmSpy = vi
      .spyOn(api, "confirmRun")
      .mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRun").mockResolvedValue(runDetail([]))
    renderUpload()

    await pick(FIT())

    expect(
      await screen.findByText(
        "Poznal jsem tuto trasu: Kolem Bystrice 10 km · 10,2 km · OL-NAT-10A (shoda 91 %)",
      ),
    ).toBeInTheDocument()
    expect(screen.getByTestId("picked-file")).toHaveTextContent(
      "Soubor: export.zip (1 kB) Soubor zůstane jen v tvém počítači.",
    )
    expect(screen.getByRole("button", { name: "Ne, vybrat jinou" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Běžel jsem bez plánu" })).toBeInTheDocument()

    await user.click(screen.getByRole("button", { name: "Ano, to je ona" }))

    await waitFor(() => {
      expect(confirmSpy).toHaveBeenCalledWith("run1", "job1-nature-1")
    })
  })

  it("lets the runner pick another route or run without a plan", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    const confirmSpy = vi
      .spyOn(api, "confirmRun")
      .mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRun").mockResolvedValue(runDetail([]))
    renderUpload()
    await pick(FIT())

    await user.click(await screen.findByRole("button", { name: "Ne, vybrat jinou" }))
    expect(screen.getByText("Podél řeky 12 km · OL-MIX-12B (shoda 40 %)")).toBeInTheDocument()
    const choose = screen.getAllByRole("button", { name: "Vybrat" })
    await user.click(choose[1])
    await waitFor(() => {
      expect(confirmSpy).toHaveBeenCalledWith("run1", "job1-mixed-2")
    })
  })

  it("confirms without a plan", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    const confirmSpy = vi
      .spyOn(api, "confirmRun")
      .mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRun").mockResolvedValue(runDetail([]))
    renderUpload()
    await pick(FIT())

    await user.click(await screen.findByRole("button", { name: "Běžel jsem bez plánu" }))
    await waitFor(() => {
      expect(confirmSpy).toHaveBeenCalledWith("run1", null)
    })
  })

  it("skips the proposal when the route comes from the link", async () => {
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    const confirmSpy = vi
      .spyOn(api, "confirmRun")
      .mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRun").mockResolvedValue(runDetail([]))
    renderUpload("/upload?route=job1-mixed-2")

    await pick(FIT())

    await waitFor(() => {
      expect(confirmSpy).toHaveBeenCalledWith("run1", "job1-mixed-2")
    })
    expect(screen.queryByText(/Poznal jsem tuto trasu/)).not.toBeInTheDocument()
    expect(await screen.findByText("Hotovo, díky!")).toBeInTheDocument()
  })

  it("asks one question at a time, saves answers and lets the runner skip", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    vi.spyOn(api, "confirmRun").mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRun").mockResolvedValue(
      runDetail([event({ id: 1 }), event({ id: 2, kind: "detour", magnitude: 120 })]),
    )
    const updateSpy = vi.spyOn(api, "updateRunEvent").mockResolvedValue(runDetail([]))
    const learnSpy = vi.spyOn(api, "learnRun").mockResolvedValue(runDetail([]))
    renderUpload("/upload?route=job1-nature-1")
    await pick(FIT())

    expect(await screen.findByText("Otázka 1 z 2")).toBeInTheDocument()
    expect(screen.getByTestId("event-question")).toHaveTextContent(
      "Tady jsi stál 42 s. Co to bylo?",
    )

    await user.click(screen.getByRole("button", { name: "Spíš jen tentokrát" }))
    await user.click(screen.getByRole("button", { name: "Železniční přejezd" }))
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith("run1", 1, {
        label: "level_crossing",
        confirmed: true,
        permanence: "occasional",
      })
    })

    expect(await screen.findByText("Otázka 2 z 2")).toBeInTheDocument()
    expect(screen.getByTestId("event-question")).toHaveTextContent("Tady ses odchýlil od trasy")
    await user.click(screen.getByRole("button", { name: "Přeskočit" }))

    expect(await screen.findByText("Hotovo, díky!")).toBeInTheDocument()
    expect(screen.getByText(/Zapamatoval jsem si 1 odpověď\./)).toBeInTheDocument()
    expect(screen.getByText(/Přeskočeno: 1\./)).toBeInTheDocument()
    expect(updateSpy).toHaveBeenCalledTimes(1)
    await waitFor(() => {
      expect(learnSpy).toHaveBeenCalledWith("run1")
    })
    expect(screen.getByRole("link", { name: "Co se naučilo" })).toHaveAttribute("href", "/learned")
    expect(screen.getByRole("link", { name: "Moje trasy" })).toHaveAttribute("href", "/?trasy=1")
  })

  it("explains why it asks, and says where and when each question is about", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    vi.spyOn(api, "confirmRun").mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRun").mockResolvedValue(
      runDetail([
        event({ id: 1, t_s: 754, context: "traffic_signals" }),
        event({ id: 2, kind: "detour", magnitude: 120 }),
      ]),
    )
    vi.spyOn(api, "updateRunEvent").mockResolvedValue(runDetail([]))
    vi.spyOn(api, "learnRun").mockResolvedValue(runDetail([]))
    renderUpload("/upload?route=job1-nature-1")
    await pick(FIT())

    expect(await screen.findByTestId("events-intro")).toHaveTextContent("Proč se ptám?")
    expect(screen.getByTestId("event-when")).toHaveTextContent(
      "Po 12:34 od startu · V mapě je tu poblíž semafor.",
    )
    expect(screen.getByRole("button", { name: "Ukázat celý běh" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "Asi ano" })).toHaveAttribute("aria-pressed", "true")

    await user.click(screen.getByRole("button", { name: "Přeskočit" }))
    expect(await screen.findByText("Otázka 2 z 2")).toBeInTheDocument()
    expect(screen.queryByTestId("events-intro")).not.toBeInTheDocument()
  })

  it("keeps an answer in the runner's own words as a note and learns nothing from it", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    vi.spyOn(api, "confirmRun").mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRun").mockResolvedValue(runDetail([event({ id: 1 })]))
    const updateSpy = vi.spyOn(api, "updateRunEvent").mockResolvedValue(runDetail([]))
    vi.spyOn(api, "learnRun").mockResolvedValue(runDetail([]))
    renderUpload("/upload?route=job1-nature-1")
    await pick(FIT())

    await user.click(await screen.findByRole("button", { name: "Něco jiného…" }))
    await user.type(
      screen.getByRole("textbox", { name: "Co se tam stalo?" }),
      "Zavazoval jsem boty",
    )
    await user.click(screen.getByRole("button", { name: "Uložit" }))
    await waitFor(() => {
      expect(updateSpy).toHaveBeenCalledWith("run1", 1, {
        label: "ignore",
        confirmed: true,
        permanence: null,
        note: "Zavazoval jsem boty",
      })
    })
  })

  it("offers the model's reading of an own note and saves it only after a yes", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "fetchHealth").mockResolvedValue({
      status: "ok",
      public: false,
      llm: true,
      ai_review: false,
    })
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    vi.spyOn(api, "confirmRun").mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRun").mockResolvedValue(runDetail([event({ id: 1 })]))
    const updateSpy = vi.spyOn(api, "updateRunEvent").mockResolvedValue(runDetail([]))
    const suggestSpy = vi.spyOn(api, "suggestEventAnswer").mockResolvedValue({
      label: "level_crossing",
      permanence: "occasional",
      summary: "Stál tu vlak na přejezdu.",
    })
    renderUpload("/upload?route=job1-nature-1")
    await pick(FIT())

    await user.click(await screen.findByRole("button", { name: "Něco jiného…" }))
    await user.type(screen.getByRole("textbox", { name: "Co se tam stalo?" }), "Stál vlak")
    await user.click(screen.getByRole("button", { name: "Uložit" }))

    expect(await screen.findByText("Stál tu vlak na přejezdu.")).toBeInTheDocument()
    expect(suggestSpy).toHaveBeenCalledWith("run1", 1, "Stál vlak")
    expect(updateSpy).toHaveBeenCalledTimes(1)
    await user.click(screen.getByRole("button", { name: "Ano, zapamatovat" }))
    await waitFor(() => {
      expect(updateSpy).toHaveBeenLastCalledWith("run1", 1, {
        label: "level_crossing",
        permanence: "occasional",
        confirmed: true,
        note: "Stál vlak",
      })
    })
  })

  it("shows the failure of an analysis and offers another file", async () => {
    const user = userEvent.setup()
    vi.spyOn(api, "uploadRun").mockResolvedValue(CREATED)
    vi.spyOn(api, "confirmRun").mockResolvedValue({ run_id: "run1", candidates: [] })
    vi.spyOn(api, "fetchRunStatus").mockResolvedValue({
      state: "error",
      phase: "error",
      progress: 0,
      message: "Rozbor selhal",
      error: "Záznam je poškozený.",
    })
    renderUpload("/upload?route=job1-nature-1")
    await pick(FIT())

    const alert = await screen.findByRole("alert")
    expect(alert).toHaveTextContent("Záznam je poškozený.")
    expect(alert).toHaveTextContent("Co teď?")
    await user.click(screen.getByRole("button", { name: "Zkusit znovu" }))
    expect(screen.getByLabelText("Soubor se záznamem běhu")).toBeInTheDocument()
  })
})
