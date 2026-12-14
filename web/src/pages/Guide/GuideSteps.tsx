import { ExternalLink } from "lucide-react"
import { buttonVariants } from "@/components/ui/button"
import { cn } from "@/lib/utils"
import { GARMIN_CONNECT_URL, GUIDE_COPY } from "./guideCopy"

interface GuideStepsProps {
  className?: string
}

/** "Jak dostanu běh z hodinek do aplikace": the numbered steps, on the guide and in the upload dialog. */
export function GuideSteps({ className }: GuideStepsProps) {
  const copy = GUIDE_COPY.fromWatch
  return (
    <ol className={cn("space-y-4 text-base", className)} aria-label={copy.title}>
      {copy.steps.map((step, index) => (
        <li key={step.text} className="flex items-start gap-3" data-testid="guide-step">
          <span
            className="flex size-10 shrink-0 items-center justify-center rounded-full bg-primary text-lg font-bold text-primary-foreground"
            aria-hidden="true"
          >
            {index + 1}
          </span>
          <div className="space-y-1 pt-1.5">
            <p className="font-medium">{step.text}</p>
            <p className="text-sm text-muted-foreground">{step.hint}</p>
            {index === 1 ? (
              <div className="pt-2">
                <a
                  href={GARMIN_CONNECT_URL}
                  target="_blank"
                  rel="noopener noreferrer"
                  className={cn(buttonVariants(), "h-11 px-4 text-base")}
                >
                  <ExternalLink className="size-4" aria-hidden="true" />
                  <span>{copy.openGarmin}</span>
                </a>
                <p className="mt-1 text-xs text-muted-foreground">{copy.openGarminHint}</p>
              </div>
            ) : null}
          </div>
        </li>
      ))}
    </ol>
  )
}
