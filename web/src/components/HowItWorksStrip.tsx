import { Link } from "react-router"
import { Button, buttonVariants } from "@/components/ui/button"
import { copy } from "@/lib/copy"
import { HOW_IT_WORKS_ICONS, howItWorksStep } from "@/lib/howItWorks"
import { useHealthQuery, useRoutesQuery, useRunsQuery } from "@/lib/queries"
import { cn } from "@/lib/utils"
import { useUiStore } from "@/stores/ui"

interface HowItWorksStripProps {
  className?: string
}

/** The four steps at the top of a page, the current one highlighted; it can be hidden for good. */
export function HowItWorksStrip({ className }: HowItWorksStripProps) {
  const text = copy.howItWorks
  const dismissed = useUiStore((state) => state.howItWorksDismissed)
  const dismiss = useUiStore((state) => state.setHowItWorksDismissed)
  const health = useHealthQuery()
  // Routes and runs are personal: in public mode the strip stays away and asks for nothing.
  const enabled = !dismissed && health.data !== undefined && !health.data.public
  const routesQuery = useRoutesQuery(undefined, enabled)
  const runsQuery = useRunsQuery(enabled)

  if (!enabled || !routesQuery.data || !runsQuery.data) return null
  const current = howItWorksStep(routesQuery.data, runsQuery.data)

  return (
    <section
      aria-label={text.title}
      className={cn("space-y-3 rounded-xl border bg-card p-4 text-base", className)}
    >
      <ol className="grid gap-2 sm:grid-cols-4">
        {text.steps.map((step, index) => {
          const number = index + 1
          const active = number === current
          const Icon = HOW_IT_WORKS_ICONS[index]
          return (
            <li
              key={step.title}
              aria-current={active ? "step" : undefined}
              data-testid={`how-step-${number}`}
              className={cn(
                "flex items-start gap-3 rounded-lg border p-3",
                active
                  ? "border-primary bg-primary/10 text-foreground"
                  : number < current
                    ? "text-foreground"
                    : "text-muted-foreground",
              )}
            >
              <span
                className={cn(
                  "flex size-9 shrink-0 items-center justify-center rounded-full text-lg font-bold",
                  active ? "bg-primary text-primary-foreground" : "bg-muted",
                )}
                aria-hidden="true"
              >
                {number}
              </span>
              <span className="space-y-1">
                <span className="flex items-center gap-1.5 font-medium">
                  <Icon className="size-4 shrink-0" aria-hidden="true" />
                  {step.title}
                </span>
                {active ? (
                  <span className="block text-sm font-semibold text-primary">{text.current}</span>
                ) : null}
              </span>
            </li>
          )
        })}
      </ol>
      <div className="flex flex-wrap justify-end gap-2">
        <Link
          to="/guide"
          className={cn(buttonVariants({ variant: "outline" }), "h-11 px-4 text-base")}
        >
          {text.guideLink}
        </Link>
        <Button
          type="button"
          variant="ghost"
          className="h-11 px-4 text-base"
          onClick={() => dismiss(true)}
        >
          {text.dismiss}
        </Button>
      </div>
    </section>
  )
}
