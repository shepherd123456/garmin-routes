import { CircleAlert } from "lucide-react"
import { Link } from "react-router"
import { Button, buttonVariants } from "@/components/ui/button"
import { copy } from "@/lib/copy"
import type { FriendlyError } from "@/lib/friendlyError"
import { cn } from "@/lib/utils"

interface FriendlyErrorCardProps {
  error: FriendlyError
  onRetry: () => void
  busy?: boolean
  className?: string
}

/** What happened, what to do, and the buttons "Zkusit znovu" and "Otevřít návod". */
export function FriendlyErrorCard({
  error,
  onRetry,
  busy = false,
  className,
}: FriendlyErrorCardProps) {
  return (
    <div
      role="alert"
      data-kind={error.kind}
      className={cn(
        "space-y-3 rounded-xl border border-destructive/40 bg-destructive/5 p-4 text-base",
        className,
      )}
    >
      <p className="flex items-start gap-2 font-semibold text-destructive">
        <CircleAlert className="mt-0.5 size-5 shrink-0" aria-hidden="true" />
        <span>{error.title}</span>
      </p>
      <p>{error.action}</p>
      {error.hints.length > 0 ? (
        <div className="space-y-1">
          <p className="font-medium">{copy.errors.whatNow}</p>
          <ul className="list-disc space-y-1 pl-5 text-sm">
            {error.hints.map((hint) => (
              <li key={hint}>{hint}</li>
            ))}
          </ul>
        </div>
      ) : null}
      <div className="flex flex-wrap gap-2">
        <Button type="button" className="h-11 px-4 text-base" disabled={busy} onClick={onRetry}>
          {error.retryLabel}
        </Button>
        <Link
          to={error.guideHref}
          className={cn(buttonVariants({ variant: "outline" }), "h-11 px-4 text-base")}
        >
          {error.guideLabel}
        </Link>
      </div>
    </div>
  )
}
