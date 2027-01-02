import { describe, expect, it } from "vitest"
import {
  buildTrack,
  cursorAfterKey,
  nearestOnTrack,
  placeOnTrack,
} from "./routeTrack"

// On the equator one thousandth of a degree is about 111 m.
const SQUARE = buildTrack([
  [0, 0],
  [0.01, 0],
  [0.01, 0.01],
  [0, 0.01],
  [0, 0],
])!
const THERE_AND_BACK = buildTrack([
  [0, 0],
  [0.01, 0],
  [0.02, 0],
  [0.01, 0],
  [0, 0],
])!

describe("a place on the route", () => {
  it("goes from a share of the length to the map", () => {
    expect(placeOnTrack(SQUARE, 0)).toMatchObject({ lon: 0, lat: 0 })
    const quarter = placeOnTrack(SQUARE, 0.375)
    expect(quarter.lon).toBeCloseTo(0.01, 6)
    expect(quarter.lat).toBeCloseTo(0.005, 4)
    expect(placeOnTrack(SQUARE, 1.7)).toMatchObject({ at: 1, lon: 0, lat: 0 })
  })

  it("goes from the map to a share of the length", () => {
    const found = nearestOnTrack(SQUARE, 0.0051, -0.0002)
    expect(found.at).toBeCloseTo(0.1275, 3)
    expect(found.lat).toBeCloseTo(0, 6)
  })

  it("stays on the same pass where the route runs there and back", () => {
    expect(nearestOnTrack(THERE_AND_BACK, 0.005, 0.00001, 0.1).at).toBeCloseTo(
      0.125,
      3,
    )
    expect(nearestOnTrack(THERE_AND_BACK, 0.005, 0.00001, 0.9).at).toBeCloseTo(
      0.875,
      3,
    )
  })

  it("has no track without a length", () => {
    expect(buildTrack([])).toBeNull()
    expect(buildTrack([[1, 1]])).toBeNull()
    expect(
      buildTrack([
        [1, 1],
        [1, 1],
      ]),
    ).toBeNull()
  })
})

describe("cursorAfterKey", () => {
  it("moves by 100 m and by a kilometre, within the route", () => {
    expect(cursorAfterKey("ArrowRight", 0.5, 10)).toBeCloseTo(0.51)
    expect(cursorAfterKey("ArrowLeft", null, 10)).toBe(0)
    expect(cursorAfterKey("PageUp", 0.95, 10)).toBe(1)
    expect(cursorAfterKey("Home", 0.4, 10)).toBe(0)
    expect(cursorAfterKey("End", 0.4, 10)).toBe(1)
  })

  it("puts the cursor away with Escape and leaves other keys alone", () => {
    expect(cursorAfterKey("Escape", 0.4, 10)).toBeNull()
    expect(cursorAfterKey("Tab", 0.4, 10)).toBeUndefined()
  })
})
