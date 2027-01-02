import "@testing-library/jest-dom/vitest"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { useState } from "react"
import { afterEach, describe, expect, it } from "vitest"
import { RouteCursorDot } from "@/components/map/RouteCursorDot"
import type { RouteFeature } from "@/lib/api"
import { RouteProfileChart } from "./components/RouteProfileChart"
import { RouteStory } from "./components/RouteStory"
import {
  describePlace,
  hasProfile,
  heightScale,
  kmTicks,
  type RouteProperties,
} from "./profile"

const ROUTE: RouteProperties = {
  id: "job1-nature-1",
  profile: "nature",
  length_km: 10,
  green_pct: 70,
  unpaved_pct: 40,
  max_dist_km: 3.1,
  overlap_pct: 5,
  hotspots_used: 1,
  landmarks: [],
  ascent_m: 62,
  descent_m: 60,
  elevation: {
    heights_m: [200, 210, 260, 230, 200],
    steepest: { from_km: 3.1, to_km: 3.3, grade_pct: 8.4 },
  },
  surfaces: [
    { from_km: 0, to_km: 6, unpaved: false },
    { from_km: 6, to_km: 10, unpaved: true },
  ],
}

/** The map's dot and the profile over one cursor, as the results page joins them. */
function Both({ route }: { route: RouteProperties }) {
  const [at, setAt] = useState<number | null>(null)
  const cursor = {
    at,
    onChange: setAt,
    lengthKm: route.length_km,
    describe: (share: number) => describePlace(route, share),
  }
  return (
    <>
      <RouteCursorDot cursor={cursor} color="#16a34a" />
      <RouteProfileChart route={route} cursor={cursor} />
    </>
  )
}

const onMap = () =>
  screen.getByRole("slider", { name: "Místo na trase v mapě" })
const onProfile = () => screen.getByRole("slider", { name: "Místo na trase" })

afterEach(cleanup)

describe("the profile of the selected route", () => {
  it("says the climb, the steepest stretch and the surfaces", () => {
    render(<Both route={ROUTE} />)
    expect(
      screen.getByText("Nastoupáš 62 m, naklesáš 60 m"),
    ).toBeInTheDocument()
    expect(
      screen.getByText("Nejprudší stoupání 8 % (3,1–3,3 km)"),
    ).toBeInTheDocument()
    expect(screen.getByText(/^zpevněný povrch/)).toHaveTextContent(
      "zpevněný povrch 6,0 km",
    )
    expect(screen.getByText(/^nezpevněný povrch/)).toHaveTextContent(
      "nezpevněný povrch 4,0 km",
    )
  })

  it("a pointer over the profile moves the place on the map", () => {
    render(<Both route={ROUTE} />)
    const plot = onProfile()
    plot.getBoundingClientRect = () => ({ left: 100, width: 400 }) as DOMRect
    fireEvent.pointerMove(plot, { clientX: 300, pointerType: "mouse" })
    expect(onMap()).toHaveAttribute(
      "aria-valuetext",
      "5,0 km, 260 m n. m., zpevněný povrch",
    )
    fireEvent.pointerLeave(plot, { pointerType: "touch" })
    expect(onMap()).toHaveAttribute("aria-valuenow", "5") // a lifted finger leaves the place there
    fireEvent.pointerLeave(plot, { pointerType: "mouse" })
    expect(onMap()).toHaveAttribute("aria-valuenow", "0")
  })

  it("keys on the map move the place in the profile, and the other way round", () => {
    render(<Both route={ROUTE} />)
    fireEvent.keyDown(onMap(), { key: "PageUp" })
    fireEvent.keyDown(onMap(), { key: "ArrowRight" })
    expect(onProfile()).toHaveAttribute("aria-valuenow", "1.1")
    fireEvent.keyDown(onProfile(), { key: "End" })
    expect(onMap()).toHaveAttribute(
      "aria-valuetext",
      "10,0 km, 200 m n. m., nezpevněný povrch",
    )
    fireEvent.keyDown(onProfile(), { key: "Escape" })
    expect(onMap()).toHaveAttribute("aria-valuenow", "0")
  })

  it("an arrow on the map's dot does not reach the map, which would pan", () => {
    let reached = 0
    render(
      <div
        ref={(element) => {
          element?.addEventListener("keydown", () => (reached += 1))
        }}
      >
        <Both route={ROUTE} />
      </div>,
    )
    fireEvent.keyDown(onMap(), { key: "ArrowRight" })
    expect(reached).toBe(0)
    fireEvent.keyDown(onMap(), { key: "a" })
    expect(reached).toBe(1)
  })

  it("without elevation only the surface is left, without an empty plot", () => {
    render(
      <Both
        route={{ ...ROUTE, elevation: null, ascent_m: null, descent_m: null }}
      />,
    )
    expect(screen.queryByTestId("height-plot")).toBeNull()
    expect(screen.queryByText(/Nastoupáš/)).toBeNull()
    expect(screen.getByTestId("surface-strip")).toBeInTheDocument()
    expect(onMap()).toHaveAttribute("aria-valuetext", "0,0 km, zpevněný povrch")
  })

  it("a job from before the profile has none", () => {
    const old = { ...ROUTE, elevation: undefined, surfaces: undefined }
    expect(hasProfile(old)).toBe(false)
    expect(hasProfile({ ...ROUTE, elevation: null, surfaces: null })).toBe(
      false,
    )
    expect(hasProfile(ROUTE)).toBe(true)
  })
})

describe("the scales", () => {
  it("a plain keeps its scale and looks like a plain", () => {
    const scale = heightScale([200, 203, 201])
    expect(scale.high - scale.low).toBeGreaterThan(40)
    expect(scale.ticks.length).toBeGreaterThanOrEqual(2)
  })

  it("ticks are round and few", () => {
    expect(heightScale([180, 420]).ticks).toEqual([200, 300, 400])
    expect(kmTicks(10.2)).toEqual([0, 2, 4, 6, 8])
    expect(kmTicks(5)).toEqual([0, 1, 2, 3, 4])
  })
})

describe("RouteStory", () => {
  const feature: RouteFeature = {
    type: "Feature",
    geometry: { type: "LineString", coordinates: [] },
    properties: { ...ROUTE, story: "Začátek vede parkem." },
  }

  it("shows the story, and nothing for a route without one", () => {
    const { rerender, container } = render(<RouteStory route={feature} />)
    expect(screen.getByText("Začátek vede parkem.")).toBeInTheDocument()
    rerender(<RouteStory route={{ ...feature, properties: ROUTE }} />)
    expect(container).toBeEmptyDOMElement()
  })
})
