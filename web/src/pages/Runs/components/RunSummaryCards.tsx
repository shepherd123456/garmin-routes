import { Card, CardContent } from "@/components/ui/card"
import type { RunDetail } from "@/lib/api"
import { formatDuration, formatKm, formatPercent, metricNumber } from "@/lib/runs"
import { RUN_COPY } from "../copy"

interface RunSummaryCardsProps {
  run: RunDetail
  plannedKm: number | null
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card>
      <CardContent className="space-y-1 pt-4">
        <p className="text-xs text-muted-foreground">{label}</p>
        <p className="font-mono text-xl font-bold tabular-nums">{value}</p>
        {hint ? <p className="text-xs text-muted-foreground">{hint}</p> : null}
      </CardContent>
    </Card>
  )
}

export function RunSummaryCards({ run, plannedKm }: RunSummaryCardsProps) {
  const copy = RUN_COPY.cards
  const metrics = run.metrics
  const followed = metricNumber(metrics, "plan_followed_pct")
  const extraKm = metricNumber(metrics, "extra_km")

  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-4" data-testid="run-summary">
      <Stat
        label={copy.length}
        value={formatKm(metricNumber(metrics, "distance_km") ?? run.distance_km)}
        hint={plannedKm !== null ? copy.lengthPlanned(formatKm(plannedKm)) : undefined}
      />
      {followed !== null ? <Stat label={copy.followed} value={formatPercent(followed)} /> : null}
      {extraKm !== null ? <Stat label={copy.extraKm} value={formatKm(extraKm)} /> : null}
      <Stat label={copy.movingTime} value={formatDuration(metricNumber(metrics, "moving_time_s"))} />
      <Stat
        label={copy.stoppedTime}
        value={formatDuration(metricNumber(metrics, "stopped_time_s"))}
      />
      <Stat label={copy.stops} value={String(metricNumber(metrics, "stops_count") ?? "–")} />
      <Stat label={copy.timeLost} value={formatDuration(metricNumber(metrics, "time_lost_s"))} />
    </div>
  )
}
