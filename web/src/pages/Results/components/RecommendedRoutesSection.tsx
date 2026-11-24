import { Download, MapPin } from "lucide-react"
import { PROFILE_COLORS } from "@/components/map"
import { Badge } from "@/components/ui/badge"
import { Button, buttonVariants } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { routeGpxUrl, type RouteFeature } from "@/lib/api"
import { cn } from "@/lib/utils"
import { RESULTS_COPY } from "../copy"

interface RecommendedRoutesSectionProps {
  routes: RouteFeature[]
  selectedRouteId: string | null
  onShowOnMap: (route: RouteFeature) => void
}

export function RecommendedRoutesSection({
  routes,
  selectedRouteId,
  onShowOnMap,
}: RecommendedRoutesSectionProps) {
  if (routes.length === 0) {
    return null
  }

  return (
    <section className="space-y-3">
      <div>
        <h3 className="text-lg font-semibold tracking-tight">
          {RESULTS_COPY.recommended.title}
        </h3>
        <p className="text-sm text-muted-foreground">
          {RESULTS_COPY.recommended.subtitle}
        </p>
      </div>

      <div className="grid gap-4 md:grid-cols-3 lg:grid-cols-1">
        {routes.map((route) => {
          const props = route.properties
          const isSelected = selectedRouteId === props.id
          return (
            <Card
              key={props.id}
              size="sm"
              className={cn(isSelected && "ring-2 ring-primary")}
            >
              <CardHeader>
                <CardTitle className="flex items-center justify-between gap-2">
                  <Badge variant="outline" className="gap-1.5">
                    <span
                      className="inline-block size-2 rounded-full"
                      style={{ backgroundColor: PROFILE_COLORS[props.profile] }}
                    />
                    <span>{RESULTS_COPY.profiles[props.profile]}</span>
                  </Badge>
                  <span className="font-mono text-base font-bold">
                    {props.length_km.toFixed(1)} km
                  </span>
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-3">
                <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
                  <dt className="text-muted-foreground">
                    {RESULTS_COPY.table.columns.greenPct}
                  </dt>
                  <dd className="text-right font-medium tabular-nums">
                    {Math.round(props.green_pct)} %
                  </dd>
                  <dt className="text-muted-foreground">
                    {RESULTS_COPY.table.columns.unpavedPct}
                  </dt>
                  <dd className="text-right font-medium tabular-nums">
                    {Math.round(props.unpaved_pct)} %
                  </dd>
                  <dt className="text-muted-foreground">
                    {RESULTS_COPY.table.columns.maxDistKm}
                  </dt>
                  <dd className="text-right font-medium tabular-nums">
                    {props.max_dist_km.toFixed(1)} km
                  </dd>
                </dl>

                <div className="flex items-center gap-2 pt-1">
                  <Button
                    type="button"
                    size="sm"
                    variant={isSelected ? "default" : "outline"}
                    onClick={() => onShowOnMap(route)}
                    className="flex-1"
                  >
                    <MapPin className="size-3.5" aria-hidden="true" />
                    <span>
                      {isSelected
                        ? RESULTS_COPY.recommended.selectedOnMap
                        : RESULTS_COPY.recommended.showOnMap}
                    </span>
                  </Button>
                  <a
                    href={routeGpxUrl(props.id)}
                    download
                    className={buttonVariants({ variant: "secondary", size: "sm" })}
                  >
                    <Download className="size-3.5" aria-hidden="true" />
                    <span>{RESULTS_COPY.recommended.downloadGpx}</span>
                  </a>
                </div>
              </CardContent>
            </Card>
          )
        })}
      </div>
    </section>
  )
}
