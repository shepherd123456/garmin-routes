import { MapView, PROFILE_COLORS } from "@/components/map"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import type { RoutesGeoJson } from "@/lib/api"
import { cn } from "@/lib/utils"
import type { BasemapId, RouteProfile } from "@/stores/ui"
import { RESULTS_COPY } from "../copy"

interface ResultsMapSectionProps {
  routes: RoutesGeoJson
  visibleProfiles: RouteProfile[]
  selectedRouteId: string | null
  basemap: BasemapId
  showOtherRoutes: boolean
  mapClassName?: string
  availableProfiles: RouteProfile[]
  onToggleProfile: (profile: RouteProfile) => void
  onResetProfiles: () => void
  onBasemapChange: (basemap: BasemapId) => void
  onShowOtherRoutesChange: (value: boolean) => void
  onSelectRoute: (routeId: string | null) => void
}

export function ResultsMapSection({
  routes,
  visibleProfiles,
  selectedRouteId,
  basemap,
  showOtherRoutes,
  mapClassName,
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
          className={mapClassName ?? "h-[28rem]"}
          routes={routes}
          visibleProfiles={visibleProfiles}
          selectedRouteId={selectedRouteId}
          showOtherRoutes={showOtherRoutes}
          basemap={basemap}
          onBasemapChange={onBasemapChange}
          onSelectRoute={(routeId) => onSelectRoute(routeId)}
        />
      </CardContent>
    </Card>
  )
}
