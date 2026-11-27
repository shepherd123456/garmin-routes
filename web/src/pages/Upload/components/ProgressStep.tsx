import { Loader2 } from "lucide-react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import type { JobStatus } from "@/lib/api"
import { UPLOAD_COPY } from "../copy"

interface ProgressStepProps {
  status: JobStatus | undefined
  loadFailed: boolean
  onRetry: () => void
}

export function ProgressStep({ status, loadFailed, onRetry }: ProgressStepProps) {
  const copy = UPLOAD_COPY.progress
  const failed = status?.state === "error" || loadFailed
  const percent = Math.round((status?.progress ?? 0) * 100)

  if (failed) {
    return (
      <Card>
        <CardContent className="space-y-3 pt-6">
          <h2 className="text-lg font-semibold">{copy.title}</h2>
          <p role="alert" className="text-sm text-destructive">
            {status?.error ?? status?.message ?? copy.failed}
          </p>
          <Button type="button" variant="outline" onClick={onRetry}>
            {copy.retry}
          </Button>
        </CardContent>
      </Card>
    )
  }

  return (
    <Card>
      <CardContent className="space-y-3 pt-6">
        <h2 className="flex items-center gap-2 text-lg font-semibold">
          <Loader2 className="size-5 animate-spin text-primary" aria-hidden="true" />
          {copy.title}
        </h2>
        <Progress value={percent} aria-label={copy.title} />
        <p className="text-sm text-muted-foreground" aria-live="polite">
          {status?.message || copy.waiting}
        </p>
      </CardContent>
    </Card>
  )
}
