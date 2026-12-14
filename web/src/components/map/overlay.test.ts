import { describe, expect, it } from "vitest"
import { isMarkerClick, lineCoordinates, overlayBounds } from "./overlay"

describe("overlayBounds", () => {
  it("wraps lines and markers", () => {
    const bounds = overlayBounds(
      [
        {
          id: "a",
          color: "#000",
          coordinates: [
            [17.2, 49.5],
            [17.3, 49.6],
          ],
        },
      ],
      [{ id: "m", color: "#000", lat: 49.7, lon: 17.1 }],
    )
    expect(bounds).toEqual([
      [17.1, 49.5],
      [17.3, 49.7],
    ])
  })

  it("is null when there is nothing to show", () => {
    expect(overlayBounds([], [])).toBeNull()
  })
})

describe("lineCoordinates", () => {
  const coordinates = [
    [17.2, 49.5],
    [17.3, 49.6],
  ]

  it("reads a bare LineString and a Feature", () => {
    expect(lineCoordinates({ type: "LineString", coordinates })).toEqual(coordinates)
    expect(
      lineCoordinates({
        type: "Feature",
        properties: {},
        geometry: { type: "LineString", coordinates },
      }),
    ).toEqual(coordinates)
  })

  it("gives nothing for anything else", () => {
    expect(lineCoordinates(null)).toEqual([])
    expect(lineCoordinates({ type: "Point", coordinates: [1, 2] })).toEqual([])
    expect(lineCoordinates({ type: "LineString", coordinates: [["x", 1]] })).toEqual([])
  })
})

describe("isMarkerClick", () => {
  it("is true inside a map marker and false elsewhere", () => {
    const marker = document.createElement("div")
    marker.className = "maplibregl-marker"
    const icon = document.createElement("button")
    marker.appendChild(icon)
    expect(isMarkerClick(icon)).toBe(true)
    expect(isMarkerClick(document.createElement("canvas"))).toBe(false)
    expect(isMarkerClick(null)).toBe(false)
  })
})
