import { Compass, Sparkles, Upload, Watch, type LucideIcon } from "lucide-react"
import type { RouteSummary, RunSummary } from "./api"

export type HowItWorksStep = 1 | 2 | 3 | 4

/** One icon per step of "Celý postup ve 4 krocích", for the strip and the guide page. */
export const HOW_IT_WORKS_ICONS: readonly LucideIcon[] = [Compass, Watch, Upload, Sparkles]

/**
 * Where the runner is: no route yet is step 1, routes without a chosen one step 2,
 * a chosen route without a run step 3, and a route with a run step 4.
 */
export function howItWorksStep(routes: RouteSummary[], runs: RunSummary[]): HowItWorksStep {
  const ran = runs.length > 0 || routes.some((r) => r.status === "ran" || r.status === "learned")
  if (ran) return 4
  if (routes.some((route) => route.status === "chosen")) return 3
  if (routes.length > 0) return 2
  return 1
}
