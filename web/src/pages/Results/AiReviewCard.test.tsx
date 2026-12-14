import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { AiReviewCard } from "./components/AiReviewCard"

function route(
  id: string,
  profile: "nature" | "far",
  title: string,
): api.RouteFeature {
  return {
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
      profile,
      length_km: 10.2,
      green_pct: 70,
      unpaved_pct: 40,
      max_dist_km: 3.1,
      overlap_pct: 5,
      hotspots_used: 1,
      landmarks: [],
      title,
    },
  } as api.RouteFeature
}

const ROUTES = [
  route("r-nature", "nature", "Kolem řeky"),
  route("r-far", "far", "Velké kolo"),
]

const REVIEW: api.RouteReview = {
  job_id: "job1",
  summary: "Velké kolo sedí nejlíp, řeka je hezčí, ale kratší.",
  best_route_id: "r-far",
  routes: [
    {
      route_id: "r-far",
      score: 8.5,
      scores: [9, 8],
      verdict: "Dlouhé klidné kolo.",
      pros: ["daleko"],
      cons: [],
    },
    {
      route_id: "r-nature",
      score: 6,
      scores: [6, 6],
      verdict: "Hodně zeleně.",
      pros: [],
      cons: ["blátivé"],
    },
  ],
  model: "gemini/gemini-x",
  provider: "gemini",
  opinions: [
    { model: "gemini/gemini-x", provider: "gemini", best_route_id: "r-far" },
    { model: "groq/gpt-oss", provider: "groq", best_route_id: "r-far" },
  ],
  agree: true,
  quality: "any",
  created_at: "2026-12-14T10:00:00+00:00",
  cached: false,
}

const STATUS: api.AiStatus = {
  configured: true,
  reachable: true,
  models_available: 5,
  allow_paid: false,
  today: { calls: 3, paid_calls: 0, tokens_in: 1, tokens_out: 1, cost_usd: 0 },
  week: { calls: 12, paid_calls: 0, tokens_in: 1, tokens_out: 1, cost_usd: 0 },
  paid_month_left_usd: null,
}

function renderCard(onShowOnMap = vi.fn()) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <AiReviewCard
        jobId="job1"
        routes={ROUTES}
        selectedRouteId={null}
        onShowOnMap={onShowOnMap}
      />
    </QueryClientProvider>,
  )
  return onShowOnMap
}

describe("AiReviewCard", () => {
  beforeEach(() => {
    vi.restoreAllMocks()
  })

  afterEach(() => {
    cleanup()
  })

  it("asks for a review and shows the scores, the pick and the spending", async () => {
    vi.spyOn(api, "fetchRouteReview").mockResolvedValue(null)
    vi.spyOn(api, "fetchAiStatus").mockResolvedValue(STATUS)
    const request = vi
      .spyOn(api, "requestRouteReview")
      .mockResolvedValue(REVIEW)
    const onShowOnMap = renderCard()

    await userEvent.click(
      await screen.findByRole("button", { name: /Ohodnotit trasy/ }),
    )
    expect(request).toHaveBeenCalledWith("job1", false)

    expect(await screen.findByText(REVIEW.summary)).toBeInTheDocument()
    expect(screen.getByLabelText("Hodnocení 8,5 z 10")).toBeInTheDocument()
    expect(
      screen.getByText(/Hodnotily 2 modely: gemini\/gemini-x, groq\/gpt-oss/),
    ).toBeInTheDocument()
    expect(screen.queryByText(/neshodly/)).not.toBeInTheDocument()
    expect(screen.getByText("Doporučeno")).toBeInTheDocument()
    expect(screen.getByText("− blátivé")).toBeInTheDocument()
    expect(
      screen.getByText(/dnes 3 dotazy \(0\.00 USD\), za 7 dní 12/),
    ).toBeInTheDocument()

    await userEvent.click(
      screen.getByRole("button", { name: /Na mapě: Velké kolo/ }),
    )
    expect(onShowOnMap).toHaveBeenCalledWith(ROUTES[1])
  })

  it("asks the strongest models for a more thorough opinion", async () => {
    vi.spyOn(api, "fetchRouteReview").mockResolvedValue({
      ...REVIEW,
      cached: true,
    })
    vi.spyOn(api, "fetchAiStatus").mockResolvedValue(STATUS)
    const request = vi
      .spyOn(api, "requestRouteReview")
      .mockResolvedValue({ ...REVIEW, quality: "best" })
    renderCard()

    expect(await screen.findByText(/uložené hodnocení/)).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole("button", { name: /Důkladnější názor/ }),
    )
    expect(request).toHaveBeenCalledWith("job1", true)
    expect(await screen.findByText(/nejsilnější modely/)).toBeInTheDocument()
  })

  it("says how to start the gate when it does not answer and shows the error", async () => {
    vi.spyOn(api, "fetchRouteReview").mockResolvedValue(null)
    vi.spyOn(api, "fetchAiStatus").mockResolvedValue({
      ...STATUS,
      reachable: false,
    })
    vi.spyOn(api, "requestRouteReview").mockRejectedValue(
      new api.ApiError(503, "AI brána neběží."),
    )
    renderCard()

    expect(await screen.findByText(/uv run ai-gate serve/)).toBeInTheDocument()
    await userEvent.click(
      screen.getByRole("button", { name: /Ohodnotit trasy/ }),
    )
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "AI brána neběží.",
    )
    expect(
      screen.getByRole("button", { name: /Zkusit znovu/ }),
    ).toBeInTheDocument()
  })

  it("shows when the models picked different loops", async () => {
    vi.spyOn(api, "fetchRouteReview").mockResolvedValue({
      ...REVIEW,
      agree: false,
      opinions: [
        {
          model: "gemini/gemini-x",
          provider: "gemini",
          best_route_id: "r-far",
        },
        { model: "groq/gpt-oss", provider: "groq", best_route_id: "r-nature" },
      ],
    })
    vi.spyOn(api, "fetchAiStatus").mockResolvedValue(STATUS)
    renderCard()

    expect(await screen.findByText(/Modely se neshodly/)).toBeInTheDocument()
    expect(
      screen.getByText(/groq\/gpt-oss doporučuje Kolem řeky · 10.2 km/),
    ).toBeInTheDocument()
  })
})
