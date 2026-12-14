import { Loader2 } from "lucide-react"
import { FriendlyErrorCard } from "@/components/FriendlyErrorCard"
import { Card, CardContent } from "@/components/ui/card"
import { Progress } from "@/components/ui/progress"
import type { JobStatus } from "@/lib/api"
import { friendlyAnalysisError, friendlyError } from "@/lib/friendlyError"
import { UPLOAD_COPY } from "../copy"

interface ProgressStepProps {
  status: JobStatus | undefined
  /** Why the status or the run could not be loaded; null while it loads fine. */
  loadError: unknown
  onRetry: () => void
}

export function ProgressStep({ status, loadError, onRetry }: ProgressStepProps) {
  const copy = UPLOAD_COPY.progress
  const percent = Math.round((status?.progress ?? 0) * 100)
  const failure =
    status?.state === "error"
      ? friendlyAnalysisError(status.error ?? status.message)
      : loadError
        ? friendlyError(loadError)
        : null

  if (failure) {
    return (
      <Card>
        <CardContent className="space-y-3 pt-6">
          <h2 className="text-lg font-semibold">{copy.title}</h2>
          <FriendlyErrorCard error={failure} onRetry={onRetry} />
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
