import { cn } from "@ui"
import { useShallow } from "zustand/react/shallow"
import { useUiStore } from "@/stores/ui"
import { MapControls } from "./MapControls"
import { MapLibreProvider } from "./MapLibreProvider"
import { extractStartFromRoutes } from "./bounds"
import type { MapCoordinate, MapViewProps } from "./types"

const DEFAULT_CENTER: MapCoordinate = { lat: 49.5938, lon: 17.2509 }

export function MapView({
  center,
  zoom = 12,
  routes,
  start,
  visibleProfiles,
  selectedRouteId,
  showOtherRoutes = false,
  basemap,
  onBasemapChange,
  onMapClick,
  onSelectRoute,
  showLegend = true,
  showBasemapSwitcher = true,
  interactive = true,
  fitBoundsPadding = 40,
  thumbnail = false,
  routeCursor,
  className,
  provider: Provider = MapLibreProvider,
}: MapViewProps) {
  const store = useUiStore(
    useShallow((state) => ({
      basemap: state.basemap,
      setBasemap: state.setBasemap,
      visibleProfiles: state.visibleProfiles,
      selectedRouteId: state.selectedRouteId,
    })),
  )

  const effectiveBasemap = basemap ?? store.basemap
  const effectiveProfiles = visibleProfiles ?? store.visibleProfiles
  const effectiveSelectedId =
    selectedRouteId !== undefined ? selectedRouteId : store.selectedRouteId
  const effectiveStart = start !== undefined ? start : extractStartFromRoutes(routes)
  const effectiveCenter = center ?? effectiveStart ?? DEFAULT_CENTER

  const handleBasemapChange = onBasemapChange ?? store.setBasemap

  return (
    <div
      className={cn("relative h-80 w-full overflow-hidden rounded-xl border bg-muted", className)}
    >
      <Provider
        center={effectiveCenter}
        zoom={zoom}
        basemap={effectiveBasemap}
        routes={routes}
        start={effectiveStart}
        visibleProfiles={effectiveProfiles}
        selectedRouteId={effectiveSelectedId}
        showOtherRoutes={showOtherRoutes}
        interactive={interactive}
        fitBoundsPadding={fitBoundsPadding}
        thumbnail={thumbnail}
        onMapClick={onMapClick}
        onSelectRoute={onSelectRoute}
        routeCursor={routeCursor}
      />
      <MapControls
        basemap={effectiveBasemap}
        onBasemapChange={handleBasemapChange}
        showBasemapSwitcher={showBasemapSwitcher}
        showLegend={showLegend}
        visibleProfiles={effectiveProfiles}
        hasStart={Boolean(effectiveStart)}
      />
    </div>
  )
}
