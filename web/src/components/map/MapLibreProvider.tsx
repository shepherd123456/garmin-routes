import "maplibre-gl/dist/maplibre-gl.css"
import type { FilterSpecification } from "maplibre-gl"
import { useEffect, useMemo, useRef } from "react"
import Map, {
  Layer,
  Marker,
  NavigationControl,
  Source,
  type LayerProps,
  type MapLayerMouseEvent,
  type MapRef,
} from "react-map-gl/maplibre"
import { getBasemapConfig } from "./basemaps"
import { computeGeoJsonBounds, filterVisibleRouteFeatures } from "./bounds"
import { PROFILE_COLORS, type MapProviderProps } from "./types"

type LineLayerProps = Extract<LayerProps, { type: "line" }>

const UNSELECTED_LAYER: LineLayerProps = {
  id: "routes-unselected",
  type: "line",
  layout: {
    "line-join": "round",
    "line-cap": "round",
  },
  paint: {
    "line-color": [
      "match",
      ["get", "profile"],
      "nature",
      PROFILE_COLORS.nature,
      "mixed",
      PROFILE_COLORS.mixed,
      "far",
      PROFILE_COLORS.far,
      PROFILE_COLORS.mixed,
    ],
    "line-width": 3.5,
    "line-opacity": 0.78,
  },
}

const SELECTED_LAYER: LineLayerProps = {
  id: "routes-selected",
  type: "line",
  layout: {
    "line-join": "round",
    "line-cap": "round",
  },
  paint: {
    "line-color": [
      "match",
      ["get", "profile"],
      "nature",
      PROFILE_COLORS.nature,
      "mixed",
      PROFILE_COLORS.mixed,
      "far",
      PROFILE_COLORS.far,
      PROFILE_COLORS.mixed,
    ],
    "line-width": 6.5,
    "line-opacity": 1,
  },
}

export function MapLibreProvider({
  center,
  zoom,
  basemap,
  routes,
  start,
  visibleProfiles,
  selectedRouteId,
  interactive,
  fitBoundsPadding,
  onMapClick,
  onSelectRoute,
}: MapProviderProps) {
  const mapRef = useRef<MapRef | null>(null)
  const basemapConfig = getBasemapConfig(basemap)

  const routeCollection = useMemo(() => {
    const features = filterVisibleRouteFeatures(routes, visibleProfiles)
    return {
      type: "FeatureCollection" as const,
      features,
    }
  }, [routes, visibleProfiles])

  const unselectedFilter = useMemo<FilterSpecification>(
    () =>
      selectedRouteId
        ? ["!=", ["get", "id"], selectedRouteId]
        : ["has", "id"],
    [selectedRouteId],
  )

  const selectedFilter = useMemo<FilterSpecification>(
    () => ["==", ["get", "id"], selectedRouteId ?? "__none__"],
    [selectedRouteId],
  )

  useEffect(() => {
    const map = mapRef.current
    if (!map) return
    const bounds = computeGeoJsonBounds(routes, visibleProfiles, selectedRouteId, null)
    if (bounds) {
      map.fitBounds(bounds, {
        padding: fitBoundsPadding,
        duration: 450,
        maxZoom: 15,
      })
    }
  }, [routes, visibleProfiles, selectedRouteId, fitBoundsPadding])

  useEffect(() => {
    const map = mapRef.current
    if (!map || (routes && routes.features.length > 0)) return
    map.easeTo({
      center: [center.lon, center.lat],
      duration: 300,
    })
  }, [center.lat, center.lon, routes])

  const handleClick = (event: MapLayerMouseEvent) => {
    const clickedRoute = event.features?.find(
      (item) => typeof item.properties?.id === "string",
    )
    if (clickedRoute && onSelectRoute) {
      onSelectRoute(String(clickedRoute.properties.id))
      return
    }
    if (onMapClick) {
      onMapClick({ lat: event.lngLat.lat, lon: event.lngLat.lng })
    }
  }

  return (
    <Map
      ref={mapRef}
      initialViewState={{
        longitude: center.lon,
        latitude: center.lat,
        zoom,
      }}
      mapStyle={basemapConfig.style}
      interactive={interactive}
      interactiveLayerIds={
        routeCollection.features.length > 0
          ? ["routes-unselected", "routes-selected"]
          : undefined
      }
      onClick={handleClick}
      cursor={onMapClick ? "crosshair" : "pointer"}
      style={{ width: "100%", height: "100%" }}
      attributionControl={{ compact: true }}
    >
      <NavigationControl position="top-left" showCompass={false} />

      {routeCollection.features.length > 0 && (
        <Source id="routes-source" type="geojson" data={routeCollection}>
          <Layer {...UNSELECTED_LAYER} filter={unselectedFilter} />
          <Layer {...SELECTED_LAYER} filter={selectedFilter} />
        </Source>
      )}

      {start && (
        <Marker longitude={start.lon} latitude={start.lat} anchor="bottom">
          <div
            title={start.label ?? "Start"}
            className="flex flex-col items-center drop-shadow-md"
          >
            <span className="rounded-full border-2 border-white bg-rose-600 px-1.5 py-0.5 text-[10px] font-semibold text-white">
              Start
            </span>
            <span className="h-2.5 w-0.5 bg-rose-600" />
            <span className="size-2.5 rounded-full border-2 border-white bg-rose-600" />
          </div>
        </Marker>
      )}
    </Map>
  )
}
