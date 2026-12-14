import { MapPin, Pause, Split, Turtle, Undo2 } from "lucide-react"
import { useMemo, type ReactNode } from "react"
import { OverlayMap, lineCoordinates, type OverlayLine, type OverlayMarker } from "@/components/map"
import type { RunEvent } from "@/lib/api"
import { MARK_KIND, eventKindColor, eventKindLabel, labelName } from "@/lib/runs"

export const PLAN_COLOR = "#2563eb"
export const ACTUAL_COLOR = "#0f172a"

const EVENT_ICONS: Record<string, ReactNode> = {
  stop: <Pause className="size-3" aria-hidden="true" />,
  skipped_segment: <Split className="size-3" aria-hidden="true" />,
  detour: <Split className="size-3" aria-hidden="true" />,
  reversed: <Undo2 className="size-3" aria-hidden="true" />,
  slow_segment: <Turtle className="size-3" aria-hidden="true" />,
  mark: <MapPin className="size-3" aria-hidden="true" />,
}

const UNPLEASANT_MARK_COLOR = "#ea580c"

function markerColor(event: RunEvent): string {
  if (event.kind === MARK_KIND && event.label === "unpleasant") return UNPLEASANT_MARK_COLOR
  return eventKindColor(event.kind)
}

function markerTitle(event: RunEvent): string {
  if (event.kind === "stop") return `${eventKindLabel(event.kind)} ${Math.round(event.magnitude)} s`
  if (event.kind === MARK_KIND && event.label) return labelName(event.label)
  return eventKindLabel(event.kind)
}

interface RunMapProps {
  /** GeoJSON LineString (or Feature) of the planned route; null without a plan. */
  plan?: unknown
  /** GeoJSON LineString (or Feature) of the recorded track. */
  actual?: unknown
  events?: readonly RunEvent[]
  activeEventId?: number | null
  onEventClick?: (eventId: number) => void
  className?: string
  /** Zoom in on one spot (a question about it) instead of showing the whole run. */
  focus?: { lat: number; lon: number; zoom?: number } | null
  /** While the runner marks a place: a click on the map gives its position. */
  onMapClick?: (coord: { lat: number; lon: number }) => void
}

/** The plan (blue, dashed), the run (dark) and a marker for every event of the run. */
export function RunMap({
  plan,
  actual,
  events = [],
  activeEventId = null,
  onEventClick,
  className,
  focus = null,
  onMapClick,
}: RunMapProps) {
  const lines = useMemo<OverlayLine[]>(() => {
    const result: OverlayLine[] = []
    const planCoords = lineCoordinates(plan)
    if (planCoords.length >= 2) {
      result.push({
        id: "plan",
        coordinates: planCoords,
        color: PLAN_COLOR,
        width: 5,
        dashed: true,
      })
    }
    const actualCoords = lineCoordinates(actual)
    if (actualCoords.length >= 2) {
      result.push({ id: "actual", coordinates: actualCoords, color: ACTUAL_COLOR, width: 3 })
    }
    return result
  }, [plan, actual])

  const markers = useMemo<OverlayMarker[]>(
    () =>
      events.map((event) => ({
        id: String(event.id),
        lat: event.lat,
        lon: event.lon,
        color: markerColor(event),
        icon: EVENT_ICONS[event.kind],
        title: markerTitle(event),
        active: event.id === activeEventId,
      })),
    [events, activeEventId],
  )

  return (
    <div className="space-y-2">
      <OverlayMap
        lines={lines}
        markers={markers}
        onMarkerClick={onEventClick ? (id) => onEventClick(Number(id)) : undefined}
        className={className}
        focus={focus}
        onMapClick={onMapClick}
        emptyLabel="Mapa nemá co zobrazit."
      />
      <p className="flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5">
          <span
            className="inline-block h-0.5 w-5 border-t-2 border-dashed"
            style={{ borderColor: PLAN_COLOR }}
            aria-hidden="true"
          />
          Plán
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span
            className="inline-block h-0.5 w-5"
            style={{ backgroundColor: ACTUAL_COLOR }}
            aria-hidden="true"
          />
          Skutečnost
        </span>
      </p>
    </div>
  )
}
