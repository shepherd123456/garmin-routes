import { ApiError, type JobStatus, type RouteFeature, type RoutesGeoJson } from "@/lib/api"
import { ALL_PROFILES, type RouteProfile } from "@/stores/ui"
import { RESULTS_COPY } from "./copy"

export function extractRouteFeatures(data: RoutesGeoJson | undefined): RouteFeature[] {
  if (!data) return []
  return data.features.filter(
    (feature): feature is RouteFeature => feature.geometry.type === "LineString",
  )
}

export function isNotFoundError(error: unknown): boolean {
  return error instanceof ApiError && error.status === 404
}

function scoreRouteForProfile(route: RouteFeature, profile: RouteProfile): number {
  const p = route.properties
  if (profile === "far") {
    return p.max_dist_km * 10 - p.overlap_pct
  }
  if (profile === "nature") {
    return p.green_pct * 1.5 + p.unpaved_pct - p.overlap_pct * 2
  }
  return p.green_pct + p.hotspots_used * 5 - p.overlap_pct * 2
}

/**
 * One recommended route per profile. The planner marks its best-scored loop (`recommended`);
 * jobs made before it did so fall back to a simple score here.
 */
export function pickRecommendedRoutes(routes: RouteFeature[]): RouteFeature[] {
  const picked: RouteFeature[] = []
  const plannerSays = routes.some((r) => typeof r.properties.recommended === "boolean")
  for (const profile of ALL_PROFILES) {
    const candidates = routes.filter((r) => r.properties.profile === profile)
    const first = candidates[0]
    if (!first) continue
    if (plannerSays) {
      picked.push(candidates.find((r) => r.properties.recommended === true) ?? first)
      continue
    }
    let best = first
    let bestScore = scoreRouteForProfile(best, profile)
    for (const candidate of candidates.slice(1)) {
      const score = scoreRouteForProfile(candidate, profile)
      if (score > bestScore) {
        best = candidate
        bestScore = score
      }
    }
    picked.push(best)
  }
  return picked
}

export function pickSelectedRouteId(
  routes: RouteFeature[],
  visibleProfiles: RouteProfile[],
  recommended: RouteFeature[],
  currentId: string | null,
): string | null {
  const visible = routes.filter((route) => visibleProfiles.includes(route.properties.profile))
  if (currentId && visible.some((route) => route.properties.id === currentId)) {
    return currentId
  }
  const fallback =
    recommended.find((route) => visibleProfiles.includes(route.properties.profile)) ?? visible[0]
  return fallback ? fallback.properties.id : null
}

export function getPhaseLabel(phase: string): string {
  const normalized = phase.trim().toLowerCase()
  return RESULTS_COPY.phases[normalized] ?? (phase || RESULTS_COPY.progress.title)
}

export function isDataBuildPhase(status: JobStatus): boolean {
  const text = `${status.phase} ${status.message}`.toLowerCase()
  return (
    text.includes("tile") ||
    text.includes("cache") ||
    text.includes("geofabrik") ||
    text.includes("20 min") ||
    text.includes("data_build")
  )
}
