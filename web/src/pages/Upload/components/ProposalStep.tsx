import { useMemo, useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { FriendlyErrorCard } from "@/components/FriendlyErrorCard"
import { RunMap } from "@/components/RunMap"
import type { RouteCandidate, RoutesGeoJson, RouteSummary } from "@/lib/api"
import type { FriendlyError } from "@/lib/friendlyError"
import { useJobRoutesQuery } from "@/lib/queries"
import { formatKm } from "@/lib/runs"
import { UPLOAD_COPY } from "../copy"

interface ProposalStepProps {
  candidates: RouteCandidate[]
  routes: RouteSummary[]
  actual: unknown
  busy: boolean
  error: FriendlyError | null
  onConfirm: (routeId: string | null) => void
  /** "Zkusit znovu" after a failed confirmation: sends the last choice again. */
  onRetry: () => void
}

function planOf(geoJson: RoutesGeoJson | undefined, routeId: string | undefined): unknown {
  if (!geoJson || !routeId) return null
  const feature = geoJson.features.find(
    (item) => "id" in item.properties && item.properties.id === routeId,
  )
  return feature ?? null
}

export function ProposalStep({
  candidates,
  routes,
  actual,
  busy,
  error,
  onConfirm,
  onRetry,
}: ProposalStepProps) {
  const copy = UPLOAD_COPY.proposal
  const suggested = candidates.find((candidate) => candidate.suggested) ?? null
  const [picking, setPicking] = useState(suggested === null)
  const [previewId, setPreviewId] = useState<string | null>(suggested?.route_id ?? null)

  const routeById = useMemo(() => new Map(routes.map((route) => [route.route_id, route])), [routes])
  const previewRoute = previewId ? routeById.get(previewId) : undefined
  const jobRoutes = useJobRoutesQuery(previewRoute?.job_id, Boolean(previewRoute))
  const plan = planOf(jobRoutes.data, previewId ?? undefined)
  const percent = (score: number) => Math.round(score * 100)

  return (
    <Card>
      <CardContent className="space-y-4 pt-6">
        <h2 className="text-lg font-semibold">{copy.title}</h2>

        {suggested ? (
          <p className="font-medium">
            {copy.recognised(
              suggested.title,
              formatKm(routeById.get(suggested.route_id)?.length_km),
              suggested.code,
              percent(suggested.score),
            )}
          </p>
        ) : (
          <p className="text-muted-foreground">{copy.notRecognised}</p>
        )}

        <RunMap plan={plan} actual={actual} className="h-72" />

        {error ? <FriendlyErrorCard error={error} busy={busy} onRetry={onRetry} /> : null}

        <div className="flex flex-wrap gap-2">
          {suggested ? (
            <Button type="button" disabled={busy} onClick={() => onConfirm(suggested.route_id)}>
              {copy.yes}
            </Button>
          ) : null}
          {suggested ? (
            <Button
              type="button"
              variant="outline"
              disabled={busy}
              onClick={() => setPicking((value) => !value)}
            >
              {copy.other}
            </Button>
          ) : null}
          <Button type="button" variant="outline" disabled={busy} onClick={() => onConfirm(null)}>
            {copy.noPlan}
          </Button>
        </div>

        {picking ? (
          <div className="space-y-2">
            <p className="text-sm font-medium">{copy.pickTitle}</p>
            {candidates.length === 0 ? (
              <p className="text-sm text-muted-foreground">{copy.noCandidates}</p>
            ) : (
              <ul className="space-y-2">
                {candidates.map((candidate) => (
                  <li
                    key={candidate.route_id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border p-2 text-sm"
                  >
                    <button
                      type="button"
                      className="text-left hover:underline"
                      onClick={() => setPreviewId(candidate.route_id)}
                    >
                      {copy.pickItem(candidate.title, candidate.code, percent(candidate.score))}
                    </button>
                    <Button
                      type="button"
                      size="sm"
                      disabled={busy}
                      onClick={() => onConfirm(candidate.route_id)}
                    >
                      Vybrat
                    </Button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}
