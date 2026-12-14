import "@testing-library/jest-dom/vitest"
import { cleanup, render, screen, within } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"
import type { RouteFeature, RouteVerdict } from "@/lib/api"
import { formatScore } from "./aiScore"
import { RoutesTable } from "./components/RoutesTable"

function route(id: string, length: number): RouteFeature {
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
      profile: "nature",
      length_km: length,
      green_pct: 50,
      unpaved_pct: 20,
      max_dist_km: 3,
      overlap_pct: 2,
      hotspots_used: 1,
      landmarks: [],
    },
  } as RouteFeature
}

const ROUTES = [route("a", 10), route("b", 11), route("c", 12)]
const verdict = (id: string, score: number): RouteVerdict => ({
  route_id: id,
  score,
  scores: [score],
  verdict: "",
  pros: [],
  cons: [],
})

describe("RoutesTable with an AI review", () => {
  afterEach(() => cleanup())

  it("has no AI column without a review", () => {
    render(
      <RoutesTable
        routes={ROUTES}
        visibleProfiles={["nature"]}
        selectedRouteId={null}
        onSelectRoute={vi.fn()}
      />,
    )
    expect(screen.queryByRole("button", { name: "AI" })).not.toBeInTheDocument()
  })

  it("shows the scores and sorts by them, unscored loops last", async () => {
    const verdicts = new Map([
      ["a", verdict("a", 6)],
      ["c", verdict("c", 8.5)],
    ])
    render(
      <RoutesTable
        routes={ROUTES}
        visibleProfiles={["nature"]}
        selectedRouteId={null}
        onSelectRoute={vi.fn()}
        aiVerdicts={verdicts}
      />,
    )
    await userEvent.click(screen.getByRole("button", { name: "AI" }))
    await userEvent.click(screen.getByRole("button", { name: "AI" }))
    const rows = screen.getAllByRole("row").slice(1)
    expect(within(rows[0]).getByText("8,5")).toBeInTheDocument()
    expect(within(rows[1]).getByText("6")).toBeInTheDocument()
    expect(within(rows[2]).getByText("–")).toBeInTheDocument()
  })

  it("formats scores the Czech way", () => {
    expect(formatScore(8)).toBe("8")
    expect(formatScore(7.5)).toBe("7,5")
  })
})

describe("RoutesTable with elevation", () => {
  afterEach(() => cleanup())

  it("shows the climb only when the loops have it and sorts by it", async () => {
    const { rerender } = render(
      <RoutesTable
        routes={ROUTES}
        visibleProfiles={["nature"]}
        selectedRouteId={null}
        onSelectRoute={vi.fn()}
      />,
    )
    expect(screen.queryByRole("button", { name: "Stoupání" })).not.toBeInTheDocument()

    const climbing = ROUTES.map((item, index) => ({
      ...item,
      properties: { ...item.properties, ascent_m: [120, 40, 75][index] },
    }))
    rerender(
      <RoutesTable
        routes={climbing}
        visibleProfiles={["nature"]}
        selectedRouteId={null}
        onSelectRoute={vi.fn()}
      />,
    )
    await userEvent.click(screen.getByRole("button", { name: "Stoupání" }))
    const rows = screen.getAllByRole("row").slice(1)
    expect(within(rows[0]).getByText("40 m")).toBeInTheDocument()
    expect(within(rows[2]).getByText("120 m")).toBeInTheDocument()
  })
})

describe("RoutesTable with path width and turns", () => {
  afterEach(() => cleanup())

  it("shows the narrowest section and turns only when the loops have them", async () => {
    const { rerender } = render(
      <RoutesTable
        routes={ROUTES}
        visibleProfiles={["nature"]}
        selectedRouteId={null}
        onSelectRoute={vi.fn()}
      />,
    )
    expect(screen.queryByRole("button", { name: "Nejužší úsek" })).not.toBeInTheDocument()
    expect(screen.queryByRole("button", { name: "Zatáčky / km" })).not.toBeInTheDocument()

    const measured = ROUTES.map((item, index) => ({
      ...item,
      properties: {
        ...item.properties,
        narrowest_m: [2, 1.5, 3][index],
        width_estimated_pct: [20, 90, 10][index],
        turns_per_km: [3.1, 1.2, 2.04][index],
        sharp_turns_per_km: [0.5, 0.1, 0.3][index],
      },
    }))
    rerender(
      <RoutesTable
        routes={measured}
        visibleProfiles={["nature"]}
        selectedRouteId={null}
        onSelectRoute={vi.fn()}
      />,
    )
    expect(screen.getByRole("button", { name: "Nejužší úsek" })).toHaveAttribute("title")
    expect(screen.getAllByText("(odhad)")).toHaveLength(1)

    await userEvent.click(screen.getByRole("button", { name: "Zatáčky / km" }))
    const rows = screen.getAllByRole("row").slice(1)
    expect(within(rows[0]).getByText("1.2")).toBeInTheDocument()
    expect(within(rows[0]).getByText("1.5 m")).toBeInTheDocument()
    expect(within(rows[2]).getByText("3.1")).toBeInTheDocument()
  })
})
