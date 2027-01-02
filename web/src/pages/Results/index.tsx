import { useEffect, useMemo, useRef } from "react"
import { Archive, Plus } from "lucide-react"
import { Link, useParams } from "react-router"
import { useShallow } from "zustand/react/shallow"
import { buttonVariants } from "@ui"
import { jobRoutesZipUrl, type RouteFeature } from "@/lib/api"
import {
  formatMinWidthChip,
  formatRoutesCountHeadline,
  mapErrorToPlainCzech,
  RESULTS_COPY,
} from "./copy"
import {
  useAiReviewEnabled,
  useHealthQuery,
  useJobRoutesQuery,
  useRouteReviewQuery,
  useRoutesQuery,
} from "@/lib/queries"
import { ALL_PROFILES, useUiStore } from "@/stores/ui"
import { AiReviewCard } from "./components/AiReviewCard"
import { GarminGuide } from "./components/GarminGuide"
import { JobProgressCard } from "./components/JobProgressCard"
import { RecommendedRoutesSection } from "./components/RecommendedRoutesSection"
import { ResultsMapSection } from "./components/ResultsMapSection"
import {
  ResultsEmptyRoutesState,
  ResultsErrorState,
  ResultsLoadingSkeleton,
  ResultsNotFoundState,
} from "./components/ResultsStates"
import { RouteStory } from "./components/RouteStory"
import { RoutesTable } from "./components/RoutesTable"
import { SelectedRouteBar } from "./components/SelectedRouteBar"
import { useJobProgress } from "./hooks/useJobProgress"
import {
  extractRouteFeatures,
  isNotFoundError,
  pickRecommendedRoutes,
  pickSelectedRouteId,
} from "./utils"

export function ResultsPage() {
  const { jobId } = useParams<{ jobId: string }>()
  const mapSectionRef = useRef<HTMLDivElement | null>(null)

  const {
    selectedRouteId,
    showOtherRoutes,
    visibleProfiles,
    basemap,
    setSelectedRouteId,
    setShowOtherRoutes,
    toggleProfile,
    setVisibleProfiles,
    setBasemap,
  } = useUiStore(
    useShallow((state) => ({
      selectedRouteId: state.selectedRouteId,
      showOtherRoutes: state.showOtherRoutes,
      visibleProfiles: state.visibleProfiles,
      basemap: state.basemap,
      setSelectedRouteId: state.setSelectedRouteId,
      setShowOtherRoutes: state.setShowOtherRoutes,
      toggleProfile: state.toggleProfile,
      setVisibleProfiles: state.setVisibleProfiles,
      setBasemap: state.setBasemap,
    })),
  )

  useEffect(() => {
    setSelectedRouteId(null)
  }, [jobId, setSelectedRouteId])

  const progress = useJobProgress(jobId)
  const isDone = progress.status?.state === "done"
  const routesQuery = useJobRoutesQuery(jobId, isDone)
  // The registry knows the names the user gave the routes and their status. It is the owner's,
  // so in public mode the page does not ask for it.
  const health = useHealthQuery()
  const registryQuery = useRoutesQuery(undefined, health.data !== undefined && !health.data.public)
  const aiReviewEnabled = useAiReviewEnabled()
  const reviewQuery = useRouteReviewQuery(jobId, aiReviewEnabled && isDone)
  const aiVerdicts = useMemo(
    () => new Map((reviewQuery.data?.routes ?? []).map((verdict) => [verdict.route_id, verdict])),
    [reviewQuery.data],
  )

  const routeFeatures = useMemo(() => extractRouteFeatures(routesQuery.data), [routesQuery.data])
  const recommendedRoutes = useMemo(() => pickRecommendedRoutes(routeFeatures), [routeFeatures])
  const availableProfiles = useMemo(
    () => Array.from(new Set(routeFeatures.map((route) => route.properties.profile))),
    [routeFeatures],
  )

  // There is always exactly one selected route: the first recommended one at start,
  // and a valid fallback when the selected route is hidden by a profile filter.
  const selectionTarget = useMemo(
    () => pickSelectedRouteId(routeFeatures, visibleProfiles, recommendedRoutes, selectedRouteId),
    [routeFeatures, visibleProfiles, recommendedRoutes, selectedRouteId],
  )
  useEffect(() => {
    if (selectionTarget !== selectedRouteId) {
      setSelectedRouteId(selectionTarget)
    }
  }, [selectionTarget, selectedRouteId, setSelectedRouteId])

  const selectedRoute = useMemo(
    () => routeFeatures.find((route) => route.properties.id === selectedRouteId) ?? null,
    [routeFeatures, selectedRouteId],
  )
  const selectedRegistryRoute = useMemo(
    () => registryQuery.data?.find((route) => route.route_id === selectedRouteId),
    [registryQuery.data, selectedRouteId],
  )

  const handleShowOnMap = (route: RouteFeature) => {
    const profile = route.properties.profile
    if (!visibleProfiles.includes(profile)) {
      setVisibleProfiles([...visibleProfiles, profile])
    }
    setSelectedRouteId(route.properties.id)
    mapSectionRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" })
  }

  const renderBody = () => {
    if (!jobId || progress.isNotFound || isNotFoundError(routesQuery.error)) {
      return <ResultsNotFoundState />
    }

    if (progress.isLoading && !progress.status) {
      return <ResultsLoadingSkeleton />
    }

    if (progress.error && !progress.status) {
      return (
        <ResultsErrorState
          message={mapErrorToPlainCzech(progress.error.message)}
          onRetry={progress.retry}
        />
      )
    }

    if (progress.status?.state === "error") {
      return (
        <ResultsErrorState
          message={mapErrorToPlainCzech(progress.status.error ?? progress.status.message)}
          onRetry={progress.retry}
        />
      )
    }

    if (progress.status && progress.status.state !== "done") {
      return <JobProgressCard status={progress.status} />
    }

    if (routesQuery.isLoading && !routesQuery.data) {
      return <ResultsLoadingSkeleton />
    }

    if (routesQuery.error) {
      return (
        <ResultsErrorState
          message={mapErrorToPlainCzech(routesQuery.error.message)}
          onRetry={() => {
            void routesQuery.refetch()
          }}
        />
      )
    }

    if (routeFeatures.length === 0) {
      return <ResultsEmptyRoutesState />
    }

    return (
      <div className="space-y-6">
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border bg-card p-5">
          <div className="flex flex-wrap items-center gap-3">
            <h2 className="text-xl font-bold tracking-tight">
              {formatRoutesCountHeadline(routeFeatures.length)}
            </h2>
            {routesQuery.data?.min_path_width_m ? (
              <span className="rounded-full border px-3 py-1 text-xs text-muted-foreground">
                {formatMinWidthChip(routesQuery.data.min_path_width_m)}
              </span>
            ) : null}
          </div>
          <a
            href={jobRoutesZipUrl(jobId)}
            download
            className={buttonVariants({ variant: "default" })}
          >
            <Archive className="size-4" aria-hidden="true" />
            <span>{RESULTS_COPY.downloads.downloadAllZip}</span>
          </a>
        </div>

        {routesQuery.data?.warnings?.map((warning) => (
          <p
            key={warning}
            role="status"
            className="rounded-xl border border-amber-500/40 bg-amber-500/10 px-5 py-3 text-sm"
          >
            {warning}
          </p>
        ))}

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.15fr)] lg:items-start">
          <div className="order-2 min-w-0 space-y-6 lg:order-1">
            <RouteStory route={selectedRoute} />

            {aiReviewEnabled ? (
              <AiReviewCard
                jobId={jobId}
                routes={routeFeatures}
                selectedRouteId={selectedRouteId}
                onShowOnMap={handleShowOnMap}
              />
            ) : null}

            <RecommendedRoutesSection
              routes={recommendedRoutes}
              selectedRouteId={selectedRouteId}
              onShowOnMap={handleShowOnMap}
            />

            <RoutesTable
              routes={routeFeatures}
              visibleProfiles={visibleProfiles}
              selectedRouteId={selectedRouteId}
              onSelectRoute={setSelectedRouteId}
              aiVerdicts={aiVerdicts}
            />
          </div>

          <div
            ref={mapSectionRef}
            className="order-1 min-w-0 scroll-mt-24 space-y-3 bg-background pb-2 lg:sticky lg:top-4 lg:z-20 lg:order-2"
          >
            <SelectedRouteBar
              route={selectedRoute}
              registryRoute={selectedRegistryRoute}
              aiVerdict={selectedRouteId ? aiVerdicts.get(selectedRouteId) : undefined}
            />
            {routesQuery.data ? (
              <ResultsMapSection
                routes={routesQuery.data}
                visibleProfiles={visibleProfiles}
                selectedRouteId={selectedRouteId}
                basemap={basemap}
                showOtherRoutes={showOtherRoutes}
                availableProfiles={availableProfiles}
                onToggleProfile={toggleProfile}
                onResetProfiles={() => setVisibleProfiles([...ALL_PROFILES])}
                onBasemapChange={setBasemap}
                onShowOtherRoutesChange={setShowOtherRoutes}
                onSelectRoute={setSelectedRouteId}
              />
            ) : null}
          </div>
        </div>

        <GarminGuide />
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h1 className="text-2xl font-bold tracking-tight">{RESULTS_COPY.pageTitle}</h1>
        <Link to="/" className={buttonVariants({ variant: "outline" })}>
          <Plus className="size-4" aria-hidden="true" />
          <span>{RESULTS_COPY.newRouteButton}</span>
        </Link>
      </div>

      {renderBody()}
    </div>
  )
}

export default ResultsPage
