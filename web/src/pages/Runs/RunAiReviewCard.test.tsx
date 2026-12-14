import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { RunAiReviewCard } from "./components/RunAiReviewCard"

const REVIEW: api.RunReview = {
  run_id: "run1",
  summary: "Běh šel podle plánu, nejvíc času stály dva semafory.",
  went_well: ["držel ses plánu"],
  next_time: ["odpověz na otázky u semaforů"],
  plan_fit: "Plán jsi dodržel z 95 %.",
  model: "gemini/gemini-x",
  provider: "gemini",
  created_at: "2026-12-14T10:00:00+00:00",
  cached: false,
}

function renderCard() {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  })
  render(
    <QueryClientProvider client={client}>
      <RunAiReviewCard runId="run1" />
    </QueryClientProvider>,
  )
}

describe("RunAiReviewCard", () => {
  beforeEach(() => vi.restoreAllMocks())
  afterEach(() => cleanup())

  it("asks for a debrief and shows it", async () => {
    vi.spyOn(api, "fetchRunReview").mockResolvedValue(null)
    const request = vi.spyOn(api, "requestRunReview").mockResolvedValue(REVIEW)
    renderCard()

    await userEvent.click(
      await screen.findByRole("button", { name: /Shrnout běh/ }),
    )
    expect(request).toHaveBeenCalledWith("run1", false)
    expect(await screen.findByText(REVIEW.summary)).toBeInTheDocument()
    expect(screen.getByText("odpověz na otázky u semaforů")).toBeInTheDocument()
    expect(screen.getByText("Napsal gemini/gemini-x")).toBeInTheDocument()

    await userEvent.click(screen.getByRole("button", { name: /Jiný pohled/ }))
    expect(request).toHaveBeenLastCalledWith("run1", true)
  })

  it("shows the gate's error", async () => {
    vi.spyOn(api, "fetchRunReview").mockResolvedValue(null)
    vi.spyOn(api, "requestRunReview").mockRejectedValue(
      new api.ApiError(503, "AI brána neběží."),
    )
    renderCard()

    await userEvent.click(
      await screen.findByRole("button", { name: /Shrnout běh/ }),
    )
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "AI brána neběží.",
    )
  })
})
