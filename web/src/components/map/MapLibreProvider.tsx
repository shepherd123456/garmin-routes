import "./maplibre-worker"

import "maplibre-gl/dist/maplibre-gl.css"
import type { FilterSpecification } from "maplibre-gl"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import Map, {
  Layer,
  Marker,
  NavigationControl,
  Source,
  type LayerProps,
  type MapLayerMouseEvent,
  type MapRef,
} from "react-map-gl/maplibre"
import { useCartoKey } from "@/lib/queries"
import { getBasemapConfig } from "./basemaps"
import { computeGeoJsonBounds, filterVisibleRouteFeatures } from "./bounds"
import { computeKmMarkers } from "./kmMarkers"
import { PROFILE_COLORS, type MapProviderProps } from "./types"

type LineLayerProps = Extract<LayerProps, { type: "line" }>

const CASING_LAYER: LineLayerProps = {
  id: "routes-casing",
  type: "line",
  source: "routes-source",
  layout: {
    "line-join": "round",
    "line-cap": "round",
  },
  paint: {
    "line-color": "#ffffff",
    "line-width": 10,
    "line-opacity": 0.95,
  },
}

const UNSELECTED_LAYER: LineLayerProps = {
  id: "routes-unselected",
  type: "line",
  source: "routes-source",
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
    "line-width": 3,
    "line-opacity": 0.35,
  },
}

const SELECTED_LAYER: LineLayerProps = {
  id: "routes-selected",
  type: "line",
  source: "routes-source",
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
    "line-width": 7,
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
  showOtherRoutes = false,
  interactive,
  fitBoundsPadding,
  thumbnail = false,
  onMapClick,
  onSelectRoute,
}: MapProviderProps) {
  const mapRef = useRef<MapRef | null>(null)
  const [loaded, setLoaded] = useState(false)
  const cartoKey = useCartoKey()
  const basemapConfig = getBasemapConfig(basemap, cartoKey)

  useEffect(() => {
    setLoaded(false)
  }, [basemap])

  const routeCollection = useMemo(() => {
    const features = filterVisibleRouteFeatures(routes, visibleProfiles)
    return {
      type: "FeatureCollection" as const,
      features,
    }
  }, [routes, visibleProfiles])

  useEffect(() => {
    if (import.meta.env.DEV) {
      console.debug("[MapLibreProvider]", {
        routeFeatures: routeCollection.features.length,
        firstCoordinate: routeCollection.features[0]?.geometry.coordinates[0] ?? null,
        loaded,
      })
    }
  }, [routeCollection, loaded])

  const unselectedFilter = useMemo<FilterSpecification>(
    () => (selectedRouteId ? ["!=", ["get", "id"], selectedRouteId] : ["has", "id"]),
    [selectedRouteId],
  )

  const selectedFilter = useMemo<FilterSpecification>(
    () => ["==", ["get", "id"], selectedRouteId ?? "__none__"],
    [selectedRouteId],
  )

  // Without a selection every route stays visible, so the map is never empty.
  const othersVisible = showOtherRoutes || !selectedRouteId
  const casingFilter = selectedRouteId ? selectedFilter : unselectedFilter

  const kmMarkers = useMemo(() => {
    if (!selectedRouteId || thumbnail) return []
    const selected = routeCollection.features.find(
      (feature) => feature.properties.id === selectedRouteId,
    )
    return selected ? computeKmMarkers(selected.geometry.coordinates) : []
  }, [routeCollection, selectedRouteId, thumbnail])

  // Until the runner moves the map, it keeps the routes in view when its box changes size
  // (cards in a grid get their final width after the map has already started).
  const userMovedRef = useRef(false)

  const fitToRoutes = useCallback(() => {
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
    if (!loaded) return
    fitToRoutes()
  }, [loaded, fitToRoutes])

  useEffect(() => {
    const map = mapRef.current
    if (!loaded || !map || (routes && routes.features.length > 0)) return
    map.easeTo({
      center: [center.lon, center.lat],
      duration: 300,
    })
  }, [loaded, center.lat, center.lon, routes])

  const handleClick = (event: MapLayerMouseEvent) => {
    const clickedRoute = event.features?.find((item) => typeof item.properties?.id === "string")
    if (clickedRoute && onSelectRoute) {
      onSelectRoute(String(clickedRoute.properties.id))
      return
    }
    if (onMapClick) {
      onMapClick({ lat: event.lngLat.lat, lon: event.lngLat.lng })
    }
  }

  const hasRoutes = Boolean(routes && routes.features.length > 0)
  const hasVisibleRoutes = routeCollection.features.length > 0

  return (
    <>
      <Map
        key={basemap}
        ref={mapRef}
        initialViewState={{
          longitude: center.lon,
          latitude: center.lat,
          zoom,
        }}
        mapStyle={basemapConfig.style}
        interactive={interactive}
        interactiveLayerIds={
          hasVisibleRoutes
            ? othersVisible
              ? ["routes-unselected", "routes-selected"]
              : ["routes-selected"]
            : undefined
        }
        onLoad={() => {
          setLoaded(true)
          fitToRoutes()
          if (thumbnail) {
            // Folded behind its (i) button: the open line would cover a fifth of a preview.
            mapRef.current
              ?.getContainer()
              .querySelector(".maplibregl-ctrl-attrib")
              ?.classList.remove("maplibregl-compact-show")
          }
        }}
        onMoveStart={(event) => {
          if (event.originalEvent) userMovedRef.current = true
        }}
        onResize={() => {
          if (!userMovedRef.current) fitToRoutes()
        }}
        onClick={handleClick}
        cursor={onMapClick ? "crosshair" : "pointer"}
        style={{ width: "100%", height: "100%" }}
        attributionControl={{ compact: true }}
      >
        <NavigationControl position="top-left" showCompass={false} />

        {hasVisibleRoutes && (
          <Source id="routes-source" type="geojson" data={routeCollection}>
            <Layer {...CASING_LAYER} filter={casingFilter} />
            {othersVisible && (
              <Layer {...UNSELECTED_LAYER} filter={unselectedFilter} beforeId="routes-casing" />
            )}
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

        {kmMarkers.map((marker) => (
          <Marker
            key={`km-${marker.km}`}
            longitude={marker.lon}
            latitude={marker.lat}
            anchor="center"
          >
            <span
              title={`${marker.km}. kilometr`}
              className="flex size-5 items-center justify-center rounded-full border border-white bg-slate-900 text-[10px] font-semibold text-white shadow"
            >
              {marker.km}
            </span>
          </Marker>
        ))}
      </Map>

      {hasRoutes && !hasVisibleRoutes && (
        <div className="pointer-events-none absolute top-1/2 left-1/2 z-10 -translate-x-1/2 -translate-y-1/2 rounded-lg border bg-background/90 px-3 py-1.5 text-xs font-medium text-foreground shadow-sm backdrop-blur-xs">
          Trasy se nepodařilo vykreslit.
        </div>
      )}
    </>
  )
}
