import { Loader2 } from "lucide-react"
import { Link } from "react-router"
import { Button, buttonVariants } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { formatDuration, formatKm, formatPercent, metricNumber } from "@/lib/runs"
import type { RunDetail } from "@/lib/api"
import { UPLOAD_COPY } from "../copy"
import type { EventsResult } from "./EventsStep"

interface SummaryStepProps {
  run: RunDetail
  result: EventsResult
  saving: boolean
  saveFailed: boolean
  onAnother: () => void
}

export function SummaryStep({ run, result, saving, saveFailed, onAnother }: SummaryStepProps) {
  const copy = UPLOAD_COPY.summary
  const metrics = run.metrics
  const asked = result.answered + result.skipped

  return (
    <Card>
      <CardContent className="space-y-4 pt-6">
        <h2 className="text-lg font-semibold">{copy.title}</h2>

        <p className="text-sm text-muted-foreground">
          {formatKm(metricNumber(metrics, "distance_km"))} ·{" "}
          {formatDuration(metricNumber(metrics, "duration_s"))}
          {metricNumber(metrics, "plan_followed_pct") !== null
            ? ` · dodrženo ${formatPercent(metricNumber(metrics, "plan_followed_pct"))} plánu`
            : ""}
        </p>

        {asked === 0 ? (
          <p>{copy.noEvents}</p>
        ) : (
          <p>
            {copy.answered(result.answered)} {copy.skipped(result.skipped)}
          </p>
        )}

        {saving ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
            {copy.saving}
          </p>
        ) : null}
        {saveFailed ? (
          <p role="alert" className="text-sm text-destructive">
            {copy.saveFailed}
          </p>
        ) : null}

        <div className="flex flex-wrap gap-2">
          <Link to="/learned" className={buttonVariants()}>
            {copy.toLearned}
          </Link>
          <Link to="/routes" className={buttonVariants({ variant: "outline" })}>
            {copy.toRoutes}
          </Link>
          <Link to={`/runs/${run.id}`} className={buttonVariants({ variant: "outline" })}>
            {copy.toRun}
          </Link>
          <Button type="button" variant="ghost" onClick={onAnother}>
            {copy.another}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
