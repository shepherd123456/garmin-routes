import type { StyleSpecification } from "maplibre-gl"
import type { BasemapId } from "@/stores/ui"

export type BasemapStyle = string | StyleSpecification

export interface BasemapConfig {
  id: BasemapId
  label: string
  attribution: string
  style: BasemapStyle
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

export const BASEMAP_CONFIGS: Record<BasemapId, BasemapConfig> = {
  openfreemap: {
    id: "openfreemap",
    label: "OpenFreeMap",
    attribution: "OpenFreeMap © OpenMapTiles Data from OpenStreetMap",
    style: "https://tiles.openfreemap.org/styles/liberty",
  },
  opentopomap: {
    id: "opentopomap",
    label: "OpenTopoMap",
    attribution:
      "Map data: © OpenStreetMap contributors, SRTM | Map style: © OpenTopoMap (CC-BY-SA)",
    style: OPENTOPOMAP_STYLE,
  },
  esri: {
    id: "esri",
    label: "Esri Imagery",
    attribution:
      "Tiles © Esri — Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community",
    style: ESRI_WORLD_IMAGERY_STYLE,
  },
}

export const BASEMAP_OPTIONS: BasemapConfig[] = [
  BASEMAP_CONFIGS.openfreemap,
  BASEMAP_CONFIGS.opentopomap,
  BASEMAP_CONFIGS.esri,
]

export function getBasemapConfig(id: BasemapId): BasemapConfig {
  return BASEMAP_CONFIGS[id] ?? BASEMAP_CONFIGS.openfreemap
}
