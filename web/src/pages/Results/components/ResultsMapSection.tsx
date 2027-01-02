import { useCallback, useMemo, useState } from "react"
import { MapView, PROFILE_COLORS, type RouteCursor } from "@/components/map"
import { Button, Card, CardContent, CardHeader, CardTitle, cn } from "@ui"
import type { RoutesGeoJson } from "@/lib/api"
import type { BasemapId, RouteProfile } from "@/stores/ui"
import { RESULTS_COPY } from "../copy"
import { describePlace, hasProfile, type RouteProperties } from "../profile"
import { extractRouteFeatures } from "../utils"
import { RouteProfileChart } from "./RouteProfileChart"

interface ResultsMapSectionProps {
  routes: RoutesGeoJson
  visibleProfiles: RouteProfile[]
  selectedRouteId: string | null
  basemap: BasemapId
  showOtherRoutes: boolean
  availableProfiles: RouteProfile[]
  onToggleProfile: (profile: RouteProfile) => void
  onResetProfiles: () => void
  onBasemapChange: (basemap: BasemapId) => void
  onShowOtherRoutesChange: (value: boolean) => void
  onSelectRoute: (routeId: string | null) => void
}

/** On a wide screen the map leaves room for the profile, so that both are seen at once. */
function mapHeight(route: RouteProperties | undefined): string {
  if (route?.elevation) return "lg:h-[max(17rem,calc(100vh-37rem))]"
  return route && hasProfile(route)
    ? "lg:h-[max(17rem,calc(100vh-28rem))]"
    : "lg:h-[calc(100vh-14rem)]"
}

export function ResultsMapSection({
  routes,
  visibleProfiles,
  selectedRouteId,
  basemap,
  showOtherRoutes,
  availableProfiles,
  onToggleProfile,
  onResetProfiles,
  onBasemapChange,
  onShowOtherRoutesChange,
  onSelectRoute,
}: ResultsMapSectionProps) {
  const hasAllVisible = availableProfiles.every((profile) =>
    visibleProfiles.includes(profile),
  )
  const noneVisible = availableProfiles.every(
    (profile) => !visibleProfiles.includes(profile),
  )

  const route = useMemo(
    () => extractRouteFeatures(routes).find((r) => r.properties.id === selectedRouteId) ?? null,
    [routes, selectedRouteId],
  )
  // The place the pointer shows, shared by the map and the profile; another route starts anew.
  const [place, setPlace] = useState<{ routeId: string | null; at: number | null }>({
    routeId: null,
    at: null,
  })
  const onPlaceChange = useCallback(
    (at: number | null) => setPlace({ routeId: selectedRouteId, at }),
    [selectedRouteId],
  )
  const cursor: RouteCursor | undefined =
    route && hasProfile(route.properties)
      ? {
          at: place.routeId === selectedRouteId ? place.at : null,
          onChange: onPlaceChange,
          lengthKm: route.properties.length_km,
          describe: (at) => describePlace(route.properties, at),
        }
      : undefined

  return (
    <Card>
      <CardHeader className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <CardTitle>{RESULTS_COPY.map.title}</CardTitle>

        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted-foreground">
            {RESULTS_COPY.map.filterLabel}
          </span>
          {availableProfiles.map((profile) => {
            const active = visibleProfiles.includes(profile)
            return (
              <Button
                key={profile}
                type="button"
                size="sm"
                variant={active ? "secondary" : "outline"}
                aria-pressed={active}
                onClick={() => onToggleProfile(profile)}
                className={cn(!active && "opacity-60")}
              >
                <span
                  className="inline-block size-2 rounded-full"
                  style={{ backgroundColor: PROFILE_COLORS[profile] }}
                />
                <span>{RESULTS_COPY.profiles[profile]}</span>
              </Button>
            )
          })}
          {!hasAllVisible && (
            <Button
              type="button"
              size="sm"
              variant="ghost"
              onClick={onResetProfiles}
            >
              {RESULTS_COPY.map.resetFilters}
            </Button>
          )}
        </div>
      </CardHeader>

      <CardContent className="space-y-2">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p className="text-xs text-muted-foreground">
            Na mapě je jen vybraná trasa. Klikni na kartu, řádek tabulky nebo čáru a trasa se přepne.
          </p>
          <Button
            type="button"
            size="sm"
            variant={showOtherRoutes ? "secondary" : "outline"}
            aria-pressed={showOtherRoutes}
            onClick={() => onShowOtherRoutesChange(!showOtherRoutes)}
          >
            Zobrazit i ostatní trasy
          </Button>
        </div>
        {noneVisible && (
          <p className="text-xs text-muted-foreground">
            {RESULTS_COPY.map.allHiddenHint}
          </p>
        )}
        <MapView
          className={cn("h-[40vh]", mapHeight(route?.properties))}
          routes={routes}
          visibleProfiles={visibleProfiles}
          selectedRouteId={selectedRouteId}
          showOtherRoutes={showOtherRoutes}
          basemap={basemap}
          onBasemapChange={onBasemapChange}
          onSelectRoute={(routeId) => onSelectRoute(routeId)}
          routeCursor={cursor}
        />
        {route && cursor ? <RouteProfileChart route={route.properties} cursor={cursor} /> : null}
      </CardContent>
    </Card>
  )
}
