import type { ReactNode } from "react"
import type { LngLatBoundsTuple } from "./bounds"

export type LonLat = [number, number]

export interface OverlayLine {
  id: string
  coordinates: LonLat[]
  color: string
  width?: number
  dashed?: boolean
  opacity?: number
}

export interface OverlayMarker {
  id: string
  lat: number
  lon: number
  color: string
  /** Short text inside the dot, e.g. "42 s". */
  text?: string
  icon?: ReactNode
  title?: string
  /** The marker the user is looking at right now is drawn larger. */
  active?: boolean
}

/** Bounds around every line vertex and marker, or null when there is nothing to show. */
export function overlayBounds(
  lines: readonly OverlayLine[],
  markers: readonly OverlayMarker[],
): LngLatBoundsTuple | null {
  let minLon = Infinity
  let minLat = Infinity
  let maxLon = -Infinity
  let maxLat = -Infinity
  const add = (lon: number, lat: number) => {
    if (!Number.isFinite(lon) || !Number.isFinite(lat)) return
    minLon = Math.min(minLon, lon)
    maxLon = Math.max(maxLon, lon)
    minLat = Math.min(minLat, lat)
    maxLat = Math.max(maxLat, lat)
  }
  for (const line of lines) for (const [lon, lat] of line.coordinates) add(lon, lat)
  for (const marker of markers) add(marker.lon, marker.lat)
  if (!Number.isFinite(minLon)) return null
  return [
    [minLon, minLat],
    [maxLon, maxLat],
  ]
}

/** Coordinates of a GeoJSON LineString (bare or wrapped in a Feature); [] for anything else. */
export function lineCoordinates(geojson: unknown): LonLat[] {
  if (typeof geojson !== "object" || geojson === null) return []
  const node = geojson as { type?: unknown; geometry?: unknown; coordinates?: unknown }
  const geometry =
    node.type === "Feature" && typeof node.geometry === "object" && node.geometry !== null
      ? (node.geometry as { type?: unknown; coordinates?: unknown })
      : node
  if (geometry.type !== "LineString" || !Array.isArray(geometry.coordinates)) return []
  const result: LonLat[] = []
  for (const point of geometry.coordinates) {
    if (Array.isArray(point) && typeof point[0] === "number" && typeof point[1] === "number") {
      result.push([point[0], point[1]])
    }
  }
  return result
}

/** A click on a marker also reaches the map; such a click is not a click into the map. */
export function isMarkerClick(target: EventTarget | null): boolean {
  return target instanceof Element && target.closest(".maplibregl-marker") !== null
}
