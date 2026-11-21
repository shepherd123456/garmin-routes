import { Info, Loader2 } from "lucide-react"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card"
import { Progress, ProgressLabel, ProgressValue } from "@/components/ui/progress"
import type { JobStatus } from "@/lib/api"
import { RESULTS_COPY } from "../copy"
import { getPhaseLabel, isDataBuildPhase } from "../utils"

interface JobProgressCardProps {
  status: JobStatus
}

export function JobProgressCard({ status }: JobProgressCardProps) {
  const clamped = Math.max(0, Math.min(1, status.progress))
  const percent = Math.round(clamped * 100)
  const phaseLabel = getPhaseLabel(status.phase)
  const showDataBuildNote = isDataBuildPhase(status)

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Loader2 className="size-5 animate-spin text-primary" aria-hidden="true" />
          <span>{RESULTS_COPY.progress.title}</span>
        </CardTitle>
        <CardDescription>{status.message || phaseLabel}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <Progress value={percent}>
          <ProgressLabel>{phaseLabel}</ProgressLabel>
          <ProgressValue>{() => `${percent} %`}</ProgressValue>
        </Progress>

        {showDataBuildNote && (
          <div className="flex items-start gap-2.5 rounded-lg border border-blue-500/30 bg-blue-500/10 p-3 text-xs text-blue-900 dark:text-blue-200">
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
            <p>{RESULTS_COPY.progress.buildingDataNote}</p>
          </div>
        )}
      </CardContent>
    </Card>
  )
}
