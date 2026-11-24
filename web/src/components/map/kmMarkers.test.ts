import { describe, expect, it } from "vitest"
import { computeKmMarkers } from "./kmMarkers"

// One degree of longitude on the equator is about 111.195 km.
describe("computeKmMarkers", () => {
  it("places a marker every kilometre across several segments", () => {
    const markers = computeKmMarkers([
      [0, 0],
      [0.05, 0],
      [0.0955, 0],
    ])
    expect(markers).toHaveLength(10)
    expect(markers[0]?.km).toBe(1)
    expect(markers[0]?.lon).toBeCloseTo(1 / 111.195, 4)
    expect(markers[9]?.km).toBe(10)
    expect(markers[9]?.lat).toBeCloseTo(0, 6)
  })

  it("returns nothing for routes shorter than one kilometre", () => {
    expect(
      computeKmMarkers([
        [0, 0],
        [0.005, 0],
      ]),
    ).toEqual([])
  })

  it("drops a marker that sits right at the end of the loop", () => {
    // about 3.02 km long: markers at 1 and 2 km only, the 3 km mark is 20 m from the end
    const markers = computeKmMarkers([
      [0, 0],
      [0.02716, 0],
    ])
    expect(markers.map((marker) => marker.km)).toEqual([1, 2])
  })
})
