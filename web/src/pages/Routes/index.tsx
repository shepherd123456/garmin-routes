import { useMemo, useState } from "react"
import { Plus, Upload } from "lucide-react"
import { Link } from "react-router"
import { HowItWorksStrip } from "@/components/HowItWorksStrip"
import { Button, buttonVariants } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import type { RouteStatus, RoutesGeoJson } from "@/lib/api"
import { useJobRoutesQueries, useRoutesQuery } from "@/lib/queries"
import { ROUTES_COPY } from "./copy"
import { RouteCard } from "./components/RouteCard"

const STATUS_ORDER: RouteStatus[] = ["proposed", "chosen", "ran", "learned"]

export function RoutesPage() {
  const [statusFilter, setStatusFilter] = useState<RouteStatus | null>(null)
  const routesQuery = useRoutesQuery()
  const allRoutes = useMemo(() => routesQuery.data ?? [], [routesQuery.data])

  const jobIds = useMemo(
    () => Array.from(new Set(allRoutes.map((route) => route.job_id))),
    [allRoutes],
  )
  const jobRoutesQueries = useJobRoutesQueries(jobIds)
  const geoJsonByJob = useMemo(() => {
    const map = new Map<string, RoutesGeoJson>()
    jobIds.forEach((jobId, index) => {
      const data = jobRoutesQueries[index]?.data
      if (data) map.set(jobId, data)
    })
    return map
  }, [jobIds, jobRoutesQueries])

  const visibleRoutes = useMemo(
    () =>
      statusFilter === null
        ? allRoutes
        : allRoutes.filter((route) => route.status === statusFilter),
    [allRoutes, statusFilter],
  )
  const countByStatus = useMemo(() => {
    const counts = new Map<RouteStatus, number>()
    for (const route of allRoutes) counts.set(route.status, (counts.get(route.status) ?? 0) + 1)
    return counts
  }, [allRoutes])
  const usedStatuses = STATUS_ORDER.filter((status) => countByStatus.has(status))
  const waitingCount = allRoutes.filter((route) => route.status === "chosen").length

  /** One route's own line, so a card's mini map shows just that route. */
  const geoJsonForRoute = (jobId: string, routeId: string): RoutesGeoJson | null => {
    const jobGeoJson = geoJsonByJob.get(jobId)
    if (!jobGeoJson) return null
    const features = jobGeoJson.features.filter(
      (feature) => !("id" in feature.properties) || feature.properties.id === routeId,
    )
    return { type: "FeatureCollection", features }
  }

  const renderBody = () => {
    if (routesQuery.isLoading && !routesQuery.data) {
      return (
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {[0, 1, 2].map((key) => (
            <div key={key} className="h-72 animate-pulse rounded-xl border bg-muted/40" />
          ))}
        </div>
      )
    }

    if (routesQuery.error) {
      return (
        <Card>
          <CardContent className="space-y-3 pt-6 text-sm">
            <p>{ROUTES_COPY.loadFailed}</p>
            <Button type="button" variant="outline" onClick={() => void routesQuery.refetch()}>
              Zkusit znovu
            </Button>
          </CardContent>
        </Card>
      )
    }

    if (allRoutes.length === 0) {
      return (
        <Card>
          <CardContent className="space-y-2 pt-6">
            <p className="font-semibold">{ROUTES_COPY.empty.title}</p>
            <p className="text-sm text-muted-foreground">{ROUTES_COPY.empty.body}</p>
            <Link to="/" className={buttonVariants({ variant: "default", size: "sm" })}>
              <Plus className="size-4" aria-hidden="true" />
              <span>{ROUTES_COPY.newRouteButton}</span>
            </Link>
          </CardContent>
        </Card>
      )
    }

    return (
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {visibleRoutes.map((route) => (
          <RouteCard
            key={route.route_id}
            route={route}
            routeGeoJson={geoJsonForRoute(route.job_id, route.route_id)}
          />
        ))}
      </div>
    )
  }

  return (
    <div className="space-y-6">
      {routesQuery.data?.length === 0 ? <HowItWorksStrip /> : null}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">{ROUTES_COPY.pageTitle}</h1>
          <p className="text-sm text-muted-foreground">{ROUTES_COPY.subtitle}</p>
        </div>
        <Link to="/" className={buttonVariants({ variant: "outline" })}>
          <Plus className="size-4" aria-hidden="true" />
          <span>{ROUTES_COPY.newRouteButton}</span>
        </Link>
      </div>

      {waitingCount > 0 ? (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-primary/40 bg-primary/5 p-4"
        >
          <div>
            <p className="font-semibold">{ROUTES_COPY.waitingBanner(waitingCount)}</p>
            <p className="text-sm text-muted-foreground">{ROUTES_COPY.waitingBannerHint}</p>
          </div>
          <Link to="/upload" className={buttonVariants({ size: "sm" })}>
            <Upload className="size-4" aria-hidden="true" />
            <span>{ROUTES_COPY.card.uploadRun}</span>
          </Link>
        </div>
      ) : null}

      {usedStatuses.length > 1 ? (
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <span className="text-muted-foreground">{ROUTES_COPY.filter.label}</span>
          <Button
            type="button"
            size="sm"
            variant={statusFilter === null ? "default" : "outline"}
            onClick={() => setStatusFilter(null)}
          >
            {ROUTES_COPY.filter.all}
          </Button>
          {usedStatuses.map((status) => (
            <Button
              key={status}
              type="button"
              size="sm"
              variant={statusFilter === status ? "default" : "outline"}
              onClick={() => setStatusFilter(status)}
            >
              {ROUTES_COPY.statusLabels[status]} {countByStatus.get(status)}
            </Button>
          ))}
        </div>
      ) : null}

      {renderBody()}
    </div>
  )
}

export default RoutesPage
