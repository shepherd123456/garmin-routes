import { describe, expect, it } from "vitest"
import type { RouteFeature } from "@/lib/api"
import type { RouteProfile } from "@/stores/ui"
import { pickRecommendedRoutes, pickSelectedRouteId } from "./utils"

function makeRoute(id: string, profile: RouteProfile): RouteFeature {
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
      length_km: 12,
      green_pct: 30,
      unpaved_pct: 10,
      max_dist_km: 3,
      overlap_pct: 0,
      hotspots_used: 0,
    },
  } as unknown as RouteFeature
}

const nature = makeRoute("n1", "nature")
const mixed = makeRoute("m1", "mixed")
const far = makeRoute("f1", "far")
const all = [mixed, nature, far]
const profiles: RouteProfile[] = ["nature", "mixed", "far"]

describe("pickSelectedRouteId", () => {
  it("keeps a valid current selection", () => {
    expect(pickSelectedRouteId(all, profiles, [nature, mixed, far], "m1")).toBe("m1")
  })

  it("selects the first recommended route when nothing is selected", () => {
    expect(pickSelectedRouteId(all, profiles, [nature, mixed, far], null)).toBe("n1")
  })

  it("falls back to the next visible route when the selected profile is hidden", () => {
    expect(pickSelectedRouteId(all, ["mixed", "far"], [nature, mixed, far], "n1")).toBe("m1")
  })

  it("returns null when there are no routes or no visible profiles", () => {
    expect(pickSelectedRouteId([], profiles, [], "n1")).toBeNull()
    expect(pickSelectedRouteId(all, [], [nature], null)).toBeNull()
  })
})

describe("pickRecommendedRoutes", () => {
  const withFlag = (route: RouteFeature, recommended: boolean): RouteFeature => ({
    ...route,
    properties: { ...route.properties, recommended },
  })

  it("takes the planner's choice even when the web score would pick another loop", () => {
    const greener = { ...makeRoute("n2", "nature") }
    greener.properties = { ...greener.properties, green_pct: 90 }
    const picked = pickRecommendedRoutes([withFlag(nature, true), withFlag(greener, false)])
    expect(picked.map((r) => r.properties.id)).toEqual(["n1"])
  })

  it("scores older jobs itself", () => {
    const greener = { ...makeRoute("n2", "nature") }
    greener.properties = { ...greener.properties, green_pct: 90 }
    expect(pickRecommendedRoutes([nature, greener]).map((r) => r.properties.id)).toEqual(["n2"])
  })
})
