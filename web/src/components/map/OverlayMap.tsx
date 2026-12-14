import "./maplibre-worker"

import "maplibre-gl/dist/maplibre-gl.css"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import Map, {
  Layer,
  Marker,
  NavigationControl,
  Source,
  type LayerProps,
  type MapRef,
} from "react-map-gl/maplibre"
import { cn } from "@/lib/utils"
import { useUiStore } from "@/stores/ui"
import { useCartoKey } from "@/lib/queries"
import { getBasemapConfig } from "./basemaps"
import { isMarkerClick, overlayBounds, type OverlayLine, type OverlayMarker } from "./overlay"

type LineLayerProps = Extract<LayerProps, { type: "line" }>

const SOLID_LAYER: LineLayerProps = {
  id: "overlay-solid",
  type: "line",
  source: "overlay-lines",
  filter: ["!=", ["get", "dashed"], true],
  layout: { "line-join": "round", "line-cap": "round" },
  paint: {
    "line-color": ["get", "color"],
    "line-width": ["get", "width"],
    "line-opacity": ["get", "opacity"],
  },
}

const DASHED_LAYER: LineLayerProps = {
  id: "overlay-dashed",
  type: "line",
  source: "overlay-lines",
  filter: ["==", ["get", "dashed"], true],
  layout: { "line-join": "round", "line-cap": "butt" },
  paint: {
    "line-color": ["get", "color"],
    "line-width": ["get", "width"],
    "line-opacity": ["get", "opacity"],
    "line-dasharray": [2, 2],
  },
}

export interface OverlayMapProps {
  lines?: readonly OverlayLine[]
  markers?: readonly OverlayMarker[]
  onMarkerClick?: (markerId: string) => void
  interactive?: boolean
  className?: string
  /** Shown when there is nothing to draw. */
  emptyLabel?: string
  /** Zoom in on one spot instead of fitting every line and marker. */
  focus?: { lat: number; lon: number; zoom?: number } | null
  /** A click on the map itself (not on a marker); the cursor becomes a crosshair. */
  onMapClick?: (coord: { lat: number; lon: number }) => void
}

/** A map that draws plain lines and dots; the run and "learned" pages use it. */
export function OverlayMap({
  lines = [],
  markers = [],
  onMarkerClick,
  interactive = true,
  className,
  emptyLabel,
  focus = null,
  onMapClick,
}: OverlayMapProps) {
  const mapRef = useRef<MapRef | null>(null)
  // The map is rebuilt when the basemap changes, so "loaded" belongs to one basemap.
  const [loadedBasemap, setLoadedBasemap] = useState<string | null>(null)
  const basemap = useUiStore((state) => state.basemap)
  const cartoKey = useCartoKey()
  const basemapConfig = getBasemapConfig(basemap, cartoKey)

  const loaded = loadedBasemap === basemap

  const bounds = useMemo(() => overlayBounds(lines, markers), [lines, markers])

  const collection = useMemo(
    () => ({
      type: "FeatureCollection" as const,
      features: lines
        .filter((line) => line.coordinates.length >= 2)
        .map((line) => ({
          type: "Feature" as const,
          properties: {
            id: line.id,
            color: line.color,
            width: line.width ?? 4,
            dashed: line.dashed ?? false,
            opacity: line.opacity ?? 1,
          },
          geometry: { type: "LineString" as const, coordinates: line.coordinates },
        })),
    }),
    [lines],
  )

  const focusLat = focus?.lat
  const focusLon = focus?.lon
  const focusZoom = focus?.zoom ?? 17

  const fit = useCallback(() => {
    const map = mapRef.current
    if (!map) return
    if (focusLat !== undefined && focusLon !== undefined) {
      map.jumpTo({ center: [focusLon, focusLat], zoom: focusZoom })
      return
    }
    if (!bounds) return
    map.fitBounds(bounds, { padding: 40, duration: 0, maxZoom: 16 })
  }, [bounds, focusLat, focusLon, focusZoom])

  useEffect(() => {
    if (loaded) fit()
  }, [loaded, fit])

  const center = bounds
    ? { lon: (bounds[0][0] + bounds[1][0]) / 2, lat: (bounds[0][1] + bounds[1][1]) / 2 }
    : { lon: 17.2509, lat: 49.5938 }

  return (
    <div
      className={cn("relative h-80 w-full overflow-hidden rounded-xl border bg-muted", className)}
    >
      <Map
        key={basemap}
        ref={mapRef}
        initialViewState={{ longitude: center.lon, latitude: center.lat, zoom: 13 }}
        mapStyle={basemapConfig.style}
        interactive={interactive}
        onLoad={() => {
          setLoadedBasemap(basemap)
          fit()
        }}
        onClick={
          onMapClick
            ? (event) => {
                if (isMarkerClick(event.originalEvent.target)) return
                onMapClick({ lat: event.lngLat.lat, lon: event.lngLat.lng })
              }
            : undefined
        }
        cursor={onMapClick ? "crosshair" : undefined}
        style={{ width: "100%", height: "100%" }}
        attributionControl={{ compact: true }}
      >
        <NavigationControl position="top-left" showCompass={false} />

        {collection.features.length > 0 && (
          <Source id="overlay-lines" type="geojson" data={collection}>
            <Layer {...SOLID_LAYER} />
            <Layer {...DASHED_LAYER} />
          </Source>
        )}

        {markers.map((marker) => (
          <Marker key={marker.id} longitude={marker.lon} latitude={marker.lat} anchor="center">
            <button
              type="button"
              title={marker.title}
              aria-label={marker.title ?? marker.text ?? "Značka"}
              onClick={() => onMarkerClick?.(marker.id)}
              style={{ backgroundColor: marker.color }}
              className={cn(
                "flex items-center justify-center rounded-full border-2 border-white text-[10px] font-semibold text-white shadow",
                marker.active ? "h-7 min-w-7 px-1.5 ring-2 ring-foreground" : "h-5 min-w-5 px-1",
                onMarkerClick ? "cursor-pointer" : "cursor-default",
              )}
            >
              {marker.icon ?? marker.text}
            </button>
          </Marker>
        ))}
      </Map>

      {emptyLabel && !bounds ? (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-sm text-muted-foreground">
          {emptyLabel}
        </div>
      ) : null}
    </div>
  )
}
