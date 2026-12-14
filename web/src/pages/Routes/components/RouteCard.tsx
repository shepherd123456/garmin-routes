import { Download, Map as MapIcon, Upload } from "lucide-react"
import { Link } from "react-router"
import { MapView, PROFILE_COLORS, PROFILE_LABELS } from "@/components/map"
import { Badge } from "@/components/ui/badge"
import { buttonVariants } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { routeGpxUrl, type RouteFeature, type RouteSummary, type RoutesGeoJson } from "@/lib/api"
import type { RouteProfile } from "@/stores/ui"
import { ROUTES_COPY, formatRouteDate } from "../copy"

interface RouteCardProps {
  route: RouteSummary
  routeGeoJson?: RoutesGeoJson | null
}

const STATUS_VARIANTS: Record<RouteSummary["status"], "default" | "secondary" | "outline"> = {
  proposed: "outline",
  chosen: "default",
  ran: "secondary",
  learned: "secondary",
}

function routeAscent(geoJson: RoutesGeoJson | null | undefined, routeId: string): number | null {
  const feature = geoJson?.features.find(
    (item): item is RouteFeature => "id" in item.properties && item.properties.id === routeId,
  )
  return feature?.properties.ascent_m ?? null
}

export function RouteCard({ route, routeGeoJson }: RouteCardProps) {
  const copy = ROUTES_COPY.card
  const profile = route.profile as RouteProfile
  const color = PROFILE_COLORS[profile] ?? PROFILE_COLORS.mixed
  const date = formatRouteDate(route.created_at)
  // The registry summary has no elevation; the job's GeoJSON does (older jobs have none).
  const ascentM = routeAscent(routeGeoJson, route.route_id)

  return (
    <Card className="overflow-hidden" data-testid={`route-card-${route.route_id}`}>
      <div className="h-32 w-full bg-muted">
        {routeGeoJson ? (
          <MapView
            routes={routeGeoJson}
            selectedRouteId={route.route_id}
            visibleProfiles={[profile]}
            interactive={false}
            showLegend={false}
            showBasemapSwitcher={false}
            fitBoundsPadding={20}
            thumbnail
            className="h-32 w-full"
          />
        ) : (
          <div className="flex h-full items-center justify-center text-xs text-muted-foreground">
            <MapIcon className="mr-1.5 size-4" aria-hidden="true" />
            <span>{route.start_label ?? ""}</span>
          </div>
        )}
      </div>

      <CardContent className="space-y-3 pt-4">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <p className="truncate font-semibold" title={route.display_title}>
              {route.display_title}
            </p>
          </div>
          <Badge
            variant={STATUS_VARIANTS[route.status]}
            title={ROUTES_COPY.statusHints[route.status]}
          >
            {ROUTES_COPY.statusLabels[route.status]}
          </Badge>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="font-mono text-sm font-bold tabular-nums">
            {route.length_km.toFixed(1)} km
          </span>
          {ascentM != null ? (
            <span className="tabular-nums text-muted-foreground">{copy.ascent(ascentM)}</span>
          ) : null}
          <Badge variant="outline" style={{ borderColor: color, color }} className="font-normal">
            {PROFILE_LABELS[profile] ?? route.profile}
          </Badge>
          {date ? <span className="text-muted-foreground">{date}</span> : null}
        </div>

        {route.landmarks.length > 0 ? (
          <p className="truncate text-xs text-muted-foreground">
            {copy.landmarksLabel} {route.landmarks.join(", ")}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-2">
          {route.status === "chosen" ? (
            <Link
              to={`/upload?route=${encodeURIComponent(route.route_id)}`}
              className={buttonVariants({ size: "sm" })}
            >
              <Upload className="size-3.5" aria-hidden="true" />
              <span>{copy.uploadRun}</span>
            </Link>
          ) : null}
          <Link
            to={`/results/${route.job_id}`}
            className={buttonVariants({ size: "sm", variant: "outline" })}
          >
            <MapIcon className="size-3.5" aria-hidden="true" />
            <span>{copy.openJob}</span>
          </Link>
          {route.gpx_available ? (
            <a
              href={routeGpxUrl(route.route_id)}
              download
              className={buttonVariants({ size: "sm", variant: "ghost" })}
            >
              <Download className="size-3.5" aria-hidden="true" />
              <span>{copy.downloadGpx}</span>
            </a>
          ) : (
            <span className="text-xs text-muted-foreground">{copy.noGpx}</span>
          )}
        </div>
      </CardContent>
    </Card>
  )
}
