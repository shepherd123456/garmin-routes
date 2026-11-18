import type { RouteFeature, RoutesGeoJson } from "@/lib/api"
import type { RouteProfile } from "@/stores/ui"
import type { MapStartPoint } from "./types"

export type LngLatBoundsTuple = [[number, number], [number, number]]

type GeoJsonFeature = RoutesGeoJson["features"][number]
type StartFeature = Extract<GeoJsonFeature, { geometry: { type: "Point" } }>

function isRouteFeature(feature: GeoJsonFeature): feature is RouteFeature {
  return feature.geometry.type === "LineString" && "profile" in feature.properties
}

function isStartFeature(feature: GeoJsonFeature): feature is StartFeature {
  return feature.geometry.type === "Point" && "kind" in feature.properties
}

export function filterVisibleRouteFeatures(
  routes: RoutesGeoJson | null | undefined,
  visibleProfiles: RouteProfile[],
): RouteFeature[] {
  if (!routes) return []
  const allowed = new Set<string>(visibleProfiles)
  return routes.features.filter(
    (feature): feature is RouteFeature =>
      isRouteFeature(feature) && allowed.has(feature.properties.profile),
  )
}

export function extractStartFromRoutes(
  routes: RoutesGeoJson | null | undefined,
): MapStartPoint | null {
  if (!routes) return null
  for (const feature of routes.features) {
    if (isStartFeature(feature)) {
      const [lon, lat] = feature.geometry.coordinates
      return {
        lat,
        lon,
        label: feature.properties.label ?? null,
      }
    }
  }
  return null
}

export function computeGeoJsonBounds(
  routes: RoutesGeoJson | null | undefined,
  visibleProfiles: RouteProfile[],
  selectedRouteId: string | null,
  start?: MapStartPoint | null,
): LngLatBoundsTuple | null {
  const visibleRoutes = filterVisibleRouteFeatures(routes, visibleProfiles)
  const targetRoutes = selectedRouteId
    ? visibleRoutes.filter((feature) => feature.properties.id === selectedRouteId)
    : visibleRoutes

  const coords: [number, number][] = []
  for (const feature of targetRoutes) {
    for (const pt of feature.geometry.coordinates) {
      if (pt.length >= 2) {
        coords.push([pt[0], pt[1]])
      }
    }
  }

  if (coords.length === 0 && start) {
    coords.push([start.lon, start.lat])
  }
  if (coords.length === 0) {
    return null
  }

  let minLon = Infinity
  let minLat = Infinity
  let maxLon = -Infinity
  let maxLat = -Infinity

  for (const [lon, lat] of coords) {
    if (lon < minLon) minLon = lon
    if (lat < minLat) minLat = lat
    if (lon > maxLon) maxLon = lon
    if (lat > maxLat) maxLat = lat
  }

  if (minLon === maxLon && minLat === maxLat) {
    const pad = 0.005
    return [
      [minLon - pad, minLat - pad],
      [maxLon + pad, maxLat + pad],
    ]
  }

  return [
    [minLon, minLat],
    [maxLon, maxLat],
  ]
}
