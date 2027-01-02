import type { RoutesGeoJson } from "@/lib/api"
import type { BasemapId, RouteProfile } from "@/stores/ui"

export interface MapCoordinate {
  lat: number
  lon: number
}

export interface MapStartPoint extends MapCoordinate {
  label?: string | null
}

/** One place on the selected route, as a share of its length (0 start, 1 end). */
export interface RouteCursor {
  at: number | null
  onChange: (at: number | null) => void
  lengthKm: number
  /** The place in words for a screen reader. */
  describe: (at: number) => string
}

export const PROFILE_COLORS: Record<RouteProfile, string> = {
  nature: "#16a34a",
  mixed: "#2563eb",
  far: "#ea580c",
}

export const PROFILE_LABELS: Record<RouteProfile, string> = {
  nature: "Příroda a parky",
  mixed: "Mix",
  far: "Co nejdál",
}

export interface MapProviderProps {
  center: MapCoordinate
  zoom: number
  basemap: BasemapId
  routes?: RoutesGeoJson | null
  start?: MapStartPoint | null
  visibleProfiles: RouteProfile[]
  selectedRouteId: string | null
  showOtherRoutes?: boolean
  interactive: boolean
  fitBoundsPadding: number
  /** A small preview: no kilometre numbers, the attribution folded behind its (i) button. */
  thumbnail?: boolean
  onMapClick?: (coord: MapCoordinate) => void
  onSelectRoute?: (routeId: string) => void
  routeCursor?: RouteCursor
}

export type MapProviderComponent = React.ComponentType<MapProviderProps>

export interface MapViewProps {
  center?: MapCoordinate
  zoom?: number
  routes?: RoutesGeoJson | null
  start?: MapStartPoint | null
  visibleProfiles?: RouteProfile[]
  selectedRouteId?: string | null
  showOtherRoutes?: boolean
  basemap?: BasemapId
  onBasemapChange?: (basemap: BasemapId) => void
  onMapClick?: (coord: MapCoordinate) => void
  onSelectRoute?: (routeId: string) => void
  showLegend?: boolean
  showBasemapSwitcher?: boolean
  interactive?: boolean
  fitBoundsPadding?: number
  thumbnail?: boolean
  /** The place on the selected route that the map shares with the elevation profile. */
  routeCursor?: RouteCursor
  className?: string
  provider?: MapProviderComponent
}
