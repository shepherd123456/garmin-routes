import type { StyleSpecification } from "maplibre-gl"
import type { BasemapId } from "@/stores/ui"

export type BasemapStyle = string | StyleSpecification

export interface BasemapConfig {
  id: BasemapId
  label: string
  attribution: string
  style: BasemapStyle
}

const OSM_STYLE: StyleSpecification = {
  version: 8,
  sources: {
    osm: {
      type: "raster",
      tiles: ["https://tile.openstreetmap.org/{z}/{x}/{y}.png"],
      tileSize: 256,
      maxzoom: 19,
      attribution: "© OpenStreetMap contributors",
    },
  },
  layers: [{ id: "osm-layer", type: "raster", source: "osm" }],
}

const OPENTOPOMAP_STYLE: StyleSpecification = {
  version: 8,
  sources: {
    opentopomap: {
      type: "raster",
      tiles: [
        "https://a.tile.opentopomap.org/{z}/{x}/{y}.png",
        "https://b.tile.opentopomap.org/{z}/{x}/{y}.png",
        "https://c.tile.opentopomap.org/{z}/{x}/{y}.png",
      ],
      tileSize: 256,
      maxzoom: 17,
      attribution:
        "Map data: © OpenStreetMap contributors, SRTM | Map style: © OpenTopoMap (CC-BY-SA)",
    },
  },
  layers: [
    {
      id: "opentopomap-layer",
      type: "raster",
      source: "opentopomap",
    },
  ],
}

const ESRI_WORLD_IMAGERY_STYLE: StyleSpecification = {
  version: 8,
  sources: {
    esri: {
      type: "raster",
      tiles: [
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
      ],
      tileSize: 256,
      maxzoom: 19,
      attribution:
        "Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
    },
  },
  layers: [
    {
      id: "esri-layer",
      type: "raster",
      source: "esri",
    },
  ],
}

export const BASEMAP_CONFIGS: Record<Exclude<BasemapId, "carto">, BasemapConfig> = {
  osm: {
    id: "osm",
    label: "Mapa",
    attribution: "© OpenStreetMap contributors",
    style: OSM_STYLE,
  },
  opentopomap: {
    id: "opentopomap",
    label: "Topo",
    attribution:
      "Map data: © OpenStreetMap contributors, SRTM | Map style: © OpenTopoMap (CC-BY-SA)",
    style: OPENTOPOMAP_STYLE,
  },
  esri: {
    id: "esri",
    label: "Satelit",
    attribution:
      "Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
    style: ESRI_WORLD_IMAGERY_STYLE,
  },
}

export const BASEMAP_OPTIONS: BasemapConfig[] = [
  BASEMAP_CONFIGS.osm,
  BASEMAP_CONFIGS.opentopomap,
  BASEMAP_CONFIGS.esri,
]

const CARTO_ATTRIBUTION =
  '© <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors, © <a href="https://carto.com/attribution/">CARTO</a>'

/** CARTO Voyager raster tiles; needs the owner's free key on every tile URL. */
export function cartoBasemap(key: string): BasemapConfig {
  const param = encodeURIComponent(key)
  return {
    id: "carto",
    label: "Světlá",
    attribution: "© OpenStreetMap contributors, © CARTO",
    style: {
      version: 8,
      sources: {
        carto: {
          type: "raster",
          tiles: [`https://basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png?key=${param}`],
          tileSize: 256,
          maxzoom: 20,
          attribution: CARTO_ATTRIBUTION,
        },
      },
      layers: [{ id: "carto-layer", type: "raster", source: "carto" }],
    },
  }
}

/** The basemaps on offer: CARTO only when the server has a key for it. */
export function basemapOptions(cartoKey?: string | null): BasemapConfig[] {
  return cartoKey ? [...BASEMAP_OPTIONS, cartoBasemap(cartoKey)] : BASEMAP_OPTIONS
}

/** A chosen CARTO basemap falls back to the plain map when there is no key (any more). */
export function getBasemapConfig(id: BasemapId, cartoKey?: string | null): BasemapConfig {
  if (id === "carto") {
    return cartoKey ? cartoBasemap(cartoKey) : BASEMAP_CONFIGS.osm
  }
  return BASEMAP_CONFIGS[id] ?? BASEMAP_CONFIGS.osm
}
