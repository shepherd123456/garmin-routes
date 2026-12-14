import { Loader2, MapPin, RefreshCw, Sparkles } from "lucide-react"
import { useMemo } from "react"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import type { RouteFeature, RouteReview, RouteVerdict } from "@/lib/api"
import {
  useAiStatusQuery,
  useRequestRouteReviewMutation,
  useRouteReviewQuery,
} from "@/lib/queries"
import { cn } from "@/lib/utils"
import { RESULTS_COPY } from "../copy"
import { AI_REVIEW_COPY } from "../aiReviewCopy"
import { formatScore, scoreClass } from "../aiScore"

interface AiReviewCardProps {
  jobId: string
  routes: RouteFeature[]
  selectedRouteId: string | null
  onShowOnMap: (route: RouteFeature) => void
}

function routeLabel(route: RouteFeature | undefined, fallback: string): string {
  if (!route) return fallback
  const props = route.properties
  const name = props.title ?? RESULTS_COPY.profiles[props.profile]
  return `${name} · ${props.length_km.toFixed(1)} km`
}

function VerdictRow({
  verdict,
  route,
  isBest,
  isSelected,
  onShowOnMap,
}: {
  verdict: RouteVerdict
  route: RouteFeature | undefined
  isBest: boolean
  isSelected: boolean
  onShowOnMap: (route: RouteFeature) => void
}) {
  return (
    <li
      className={cn(
        "space-y-1.5 rounded-lg border p-3",
        isSelected && "ring-2 ring-primary",
      )}
    >
      <div className="flex items-start gap-3">
        <span
          className={cn(
            "inline-flex h-8 min-w-10 shrink-0 items-center justify-center rounded-md px-2 font-mono text-sm font-bold",
            scoreClass(verdict.score),
          )}
          aria-label={AI_REVIEW_COPY.scoreLabel10(formatScore(verdict.score))}
          title={[
            AI_REVIEW_COPY.scoreLabel10(formatScore(verdict.score)),
            AI_REVIEW_COPY.scoresDetail(verdict.scores),
          ]
            .filter(Boolean)
            .join(", ")}
        >
          {formatScore(verdict.score)}/10
        </span>
        <div className="min-w-0 flex-1">
          <div className="flex flex-wrap items-center gap-2">
            <span className="font-medium">
              {routeLabel(route, verdict.route_id)}
            </span>
            {isBest ? <Badge>{AI_REVIEW_COPY.best}</Badge> : null}
          </div>
          <p className="text-sm text-muted-foreground">{verdict.verdict}</p>
        </div>
        {route ? (
          <Button
            type="button"
            size="sm"
            variant="outline"
            onClick={() => onShowOnMap(route)}
            aria-label={`${AI_REVIEW_COPY.showOnMap}: ${routeLabel(route, verdict.route_id)}`}
          >
            <MapPin className="size-3.5" aria-hidden="true" />
            <span>{AI_REVIEW_COPY.showOnMap}</span>
          </Button>
        ) : null}
      </div>
      {verdict.pros.length > 0 || verdict.cons.length > 0 ? (
        <ul className="flex flex-wrap gap-x-4 gap-y-1 pl-13 text-xs">
          {verdict.pros.map((point) => (
            <li
              key={`+${point}`}
              className="text-emerald-700 dark:text-emerald-400"
            >
              + {point}
            </li>
          ))}
          {verdict.cons.map((point) => (
            <li
              key={`-${point}`}
              className="text-amber-700 dark:text-amber-400"
            >
              − {point}
            </li>
          ))}
        </ul>
      ) : null}
    </li>
  )
}

function ReviewBody({
  review,
  routesById,
  selectedRouteId,
  onShowOnMap,
}: {
  review: RouteReview
  routesById: Map<string, RouteFeature>
  selectedRouteId: string | null
  onShowOnMap: (route: RouteFeature) => void
}) {
  return (
    <div className="space-y-3">
      {review.summary ? <p className="text-sm">{review.summary}</p> : null}
      {!review.agree && review.opinions.length > 1 ? (
        <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-2 text-xs">
          <p className="font-medium">{AI_REVIEW_COPY.disagree}</p>
          <ul>
            {review.opinions.map((opinion) => (
              <li key={opinion.model}>
                {AI_REVIEW_COPY.pickBy(
                  opinion.model,
                  routeLabel(
                    routesById.get(opinion.best_route_id),
                    opinion.best_route_id,
                  ),
                )}
              </li>
            ))}
          </ul>
        </div>
      ) : null}
      <ol className="space-y-2">
        {review.routes.map((verdict) => (
          <VerdictRow
            key={verdict.route_id}
            verdict={verdict}
            route={routesById.get(verdict.route_id)}
            isBest={verdict.route_id === review.best_route_id}
            isSelected={verdict.route_id === selectedRouteId}
            onShowOnMap={onShowOnMap}
          />
        ))}
      </ol>
    </div>
  )
}

export function AiReviewCard({
  jobId,
  routes,
  selectedRouteId,
  onShowOnMap,
}: AiReviewCardProps) {
  const reviewQuery = useRouteReviewQuery(jobId)
  const statusQuery = useAiStatusQuery()
  const mutation = useRequestRouteReviewMutation(jobId)
  const routesById = useMemo(
    () => new Map(routes.map((route) => [route.properties.id, route])),
    [routes],
  )

  const review = reviewQuery.data ?? null
  const status = statusQuery.data
  const gateDown =
    status !== undefined && status.configured && !status.reachable
  const noModels =
    status !== undefined && status.reachable && status.models_available === 0

  return (
    <Card size="sm">
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Sparkles className="size-4" aria-hidden="true" />
          <span>{AI_REVIEW_COPY.title}</span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {review ? (
          <ReviewBody
            review={review}
            routesById={routesById}
            selectedRouteId={selectedRouteId}
            onShowOnMap={onShowOnMap}
          />
        ) : (
          <p className="text-sm text-muted-foreground">
            {AI_REVIEW_COPY.intro}
          </p>
        )}

        {mutation.isPending ? (
          <p className="flex items-center gap-2 text-sm" role="status">
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
            {mutation.variables
              ? AI_REVIEW_COPY.pendingBest
              : AI_REVIEW_COPY.pending}
          </p>
        ) : null}
        {mutation.error ? (
          <p className="text-sm text-destructive" role="alert">
            {mutation.error.message}
          </p>
        ) : null}
        {gateDown ? (
          <p className="text-sm text-amber-700 dark:text-amber-400">
            {AI_REVIEW_COPY.gateDown}
          </p>
        ) : null}
        {noModels ? (
          <p className="text-sm text-amber-700 dark:text-amber-400">
            {AI_REVIEW_COPY.noModels}
          </p>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="text-xs text-muted-foreground">
            {review ? (
              <span>
                {AI_REVIEW_COPY.opinionsBy(
                  review.opinions.length > 0
                    ? review.opinions.map((opinion) => opinion.model)
                    : [review.model],
                )}
                {review.quality === "best"
                  ? ` · ${AI_REVIEW_COPY.bestModels}`
                  : ""}
                {review.cached ? ` · ${AI_REVIEW_COPY.stored}` : ""}
              </span>
            ) : null}
            {status?.reachable ? (
              <span className="block">
                {AI_REVIEW_COPY.spending(
                  status.today.calls,
                  status.today.cost_usd,
                  status.week.calls,
                )}
                {status.allow_paid ? ` ${AI_REVIEW_COPY.paidOn}` : ""}
              </span>
            ) : null}
          </div>
          <Button
            type="button"
            size="sm"
            variant={review ? "outline" : "default"}
            disabled={mutation.isPending}
            title={review ? AI_REVIEW_COPY.secondOpinionHint : undefined}
            onClick={() => mutation.mutate(Boolean(review))}
          >
            {review ? (
              <RefreshCw className="size-3.5" aria-hidden="true" />
            ) : (
              <Sparkles className="size-3.5" aria-hidden="true" />
            )}
            <span>
              {review
                ? AI_REVIEW_COPY.secondOpinion
                : mutation.error
                  ? AI_REVIEW_COPY.retry
                  : AI_REVIEW_COPY.ask}
            </span>
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
