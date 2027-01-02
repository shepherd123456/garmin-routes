import { num } from "@kit"
import type { RouteFeature } from "@/lib/api"
import { RESULTS_COPY } from "./copy"

export type RouteProperties = RouteFeature["properties"]

/** A flatter route than this keeps its scale, so that a plain looks like a plain. */
const MIN_HEIGHT_RANGE_M = 40
const HEIGHT_STEPS_M = [10, 20, 50, 100, 200, 500, 1000]
const KM_STEPS = [0.5, 1, 2, 5, 10]

export function hasProfile(route: RouteProperties): boolean {
  return (
    (route.elevation?.heights_m.length ?? 0) >= 2 ||
    (route.surfaces?.length ?? 0) > 0
  )
}

/** Height at a share of the route, between two samples by their distance. */
export function heightAt(heights: readonly number[], at: number): number {
  const position = Math.min(1, Math.max(0, at)) * (heights.length - 1)
  const before = Math.floor(position)
  const after = Math.min(heights.length - 1, before + 1)
  return (
    heights[before] + (heights[after] - heights[before]) * (position - before)
  )
}

export function unpavedAt(route: RouteProperties, at: number): boolean | null {
  const km = at * route.length_km
  const surfaces = route.surfaces ?? []
  return (
    (surfaces.find((s) => km < s.to_km) ?? surfaces[surfaces.length - 1])
      ?.unpaved ?? null
  )
}

/** "4,2 km, 245 m n. m., nezpevněný povrch": one place of the route in words. */
export function describePlace(route: RouteProperties, at: number): string {
  const parts = [`${num(at * route.length_km)} km`]
  if (route.elevation) {
    parts.push(
      RESULTS_COPY.profile.height(
        num(heightAt(route.elevation.heights_m, at), 0),
      ),
    )
  }
  const unpaved = unpavedAt(route, at)
  if (unpaved !== null)
    parts.push(RESULTS_COPY.profile[unpaved ? "unpaved" : "paved"])
  return parts.join(", ")
}

export interface HeightScale {
  low: number
  high: number
  ticks: number[]
}

/** The height axis: some air around the route and two to four round numbers. */
export function heightScale(heights: readonly number[]): HeightScale {
  const lowest = Math.min(...heights)
  const highest = Math.max(...heights)
  const range = Math.max(MIN_HEIGHT_RANGE_M, highest - lowest)
  const middle = (lowest + highest) / 2
  const low = middle - range * 0.6
  const high = middle + range * 0.68 // room for the label above the top
  const step = HEIGHT_STEPS_M.find((s) => (high - low) / s <= 4) ?? 2000
  const ticks: number[] = []
  for (let t = Math.ceil(low / step) * step; t <= high; t += step) ticks.push(t)
  return { low, high, ticks }
}

/** Round kilometres under the profile, at most seven of them. */
export function kmTicks(lengthKm: number): number[] {
  const step = KM_STEPS.find((s) => lengthKm / s <= 7) ?? 20
  const ticks: number[] = []
  // The last one keeps clear of the end, where the unit stands.
  for (let i = 0; i * step <= lengthKm * 0.94; i += 1) ticks.push(i * step)
  return ticks
}

/**
 * Points "x y" of the height line between two shares of the route, in a box 1000 wide and
 * 100 high.
 */
export function linePoints(
  heights: readonly number[],
  scale: HeightScale,
  from = 0,
  to = 1,
): string[] {
  const last = heights.length - 1
  const shares = [from]
  for (let i = 0; i <= last; i += 1)
    if (i / last > from && i / last < to) shares.push(i / last)
  shares.push(to)
  return shares.map((at) => {
    const y =
      100 -
      ((heightAt(heights, at) - scale.low) / (scale.high - scale.low)) * 100
    return `${(at * 1000).toFixed(1)} ${y.toFixed(2)}`
  })
}
