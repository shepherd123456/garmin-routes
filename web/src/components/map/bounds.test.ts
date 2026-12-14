import { describe, expect, it } from "vitest"
import type { RoutesGeoJson } from "@/lib/api"
import { BASEMAP_OPTIONS, basemapOptions, getBasemapConfig } from "./basemaps"
import { computeGeoJsonBounds, extractStartFromRoutes, filterVisibleRouteFeatures } from "./bounds"

const SAMPLE_ROUTES: RoutesGeoJson = {
  type: "FeatureCollection",
  features: [
    {
      type: "Feature",
      geometry: { type: "Point", coordinates: [17.25, 49.59] },
      properties: { kind: "start", label: "Olomouc" },
    },
    {
      type: "Feature",
      geometry: {
        type: "LineString",
        coordinates: [
          [17.25, 49.59],
          [17.26, 49.6],
        ],
      },
      properties: {
        id: "r-nature",
        profile: "nature",
        length_km: 10,
        green_pct: 70,
        unpaved_pct: 50,
        max_dist_km: 3,
        overlap_pct: 2,
        hotspots_used: 1,
        landmarks: [],
      },
    },
    {
      type: "Feature",
      geometry: {
        type: "LineString",
        coordinates: [
          [17.25, 49.59],
          [17.3, 49.65],
        ],
      },
      properties: {
        id: "r-far",
        profile: "far",
        length_km: 15,
        green_pct: 30,
        unpaved_pct: 20,
        max_dist_km: 6,
        overlap_pct: 1,
        hotspots_used: 0,
        landmarks: [],
      },
    },
  ],
}

describe("map basemaps and bounds", () => {
  it("provides OSM, Topo and Esri raster basemaps with Czech labels and attribution", () => {
    expect(BASEMAP_OPTIONS.map((item) => item.id)).toEqual(["osm", "opentopomap", "esri"])
    expect(BASEMAP_OPTIONS.map((item) => item.label)).toEqual(["Mapa", "Topo", "Satelit"])
    expect(typeof getBasemapConfig("osm").style).toBe("object")
    expect(typeof getBasemapConfig("opentopomap").style).toBe("object")
    expect(getBasemapConfig("esri").attribution).toContain("Esri")
  })

  it("filters routes by visible profiles and extracts start point", () => {
    expect(filterVisibleRouteFeatures(SAMPLE_ROUTES, ["nature"])).toHaveLength(1)
    expect(extractStartFromRoutes(SAMPLE_ROUTES)).toEqual({
      lat: 49.59,
      lon: 17.25,
      label: "Olomouc",
    })
  })

  it("computes bounds for all visible routes or a selected route", () => {
    expect(computeGeoJsonBounds(SAMPLE_ROUTES, ["nature", "far"], null)).toEqual([
      [17.25, 49.59],
      [17.3, 49.65],
    ])
    expect(computeGeoJsonBounds(SAMPLE_ROUTES, ["nature", "far"], "r-nature")).toEqual([
      [17.25, 49.59],
      [17.26, 49.6],
    ])
  })
})

describe("CARTO basemap", () => {
  it("is offered only with a key, and puts the key on every tile", () => {
    expect(basemapOptions(null).map((option) => option.id)).not.toContain("carto")
    const carto = basemapOptions("k&1").find((option) => option.id === "carto")
    expect(carto?.attribution).toContain("CARTO")
    expect(JSON.stringify(carto?.style)).toContain("key=k%261")
  })

  it("falls back to the plain map when the key is gone", () => {
    expect(getBasemapConfig("carto", null).id).toBe("osm")
  })
})
