import { Download } from "lucide-react"
import { PROFILE_COLORS } from "@/components/map"
import { buttonVariants } from "@/components/ui/button"
import { routeGpxUrl, type RouteFeature } from "@/lib/api"
import { RESULTS_COPY } from "../copy"

interface SelectedRouteBarProps {
  route: RouteFeature | null
}

function Stat({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex gap-1">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium tabular-nums">{value}</dd>
    </div>
  )
}

export function SelectedRouteBar({ route }: SelectedRouteBarProps) {
  if (!route) {
    return (
      <div className="rounded-xl border border-dashed p-3 text-sm text-muted-foreground">
        Klikni na kartu, řádek tabulky nebo čáru v mapě a trasa se zobrazí.
      </div>
    )
  }

  const props = route.properties
  const color = PROFILE_COLORS[props.profile]
  const columns = RESULTS_COPY.table.columns

  return (
    <div
      className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border bg-card p-3"
      style={{ borderLeft: `4px solid ${color}` }}
      aria-live="polite"
    >
      <div className="flex items-center gap-2">
        <span
          className="inline-block size-2.5 rounded-full"
          style={{ backgroundColor: color }}
          aria-hidden="true"
        />
        <span className="font-semibold">{RESULTS_COPY.profiles[props.profile]}</span>
        <span className="font-mono text-base font-bold tabular-nums">
          {props.length_km.toFixed(1)} km
        </span>
      </div>

      <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        <Stat label={columns.greenPct} value={`${Math.round(props.green_pct)} %`} />
        <Stat label={columns.unpavedPct} value={`${Math.round(props.unpaved_pct)} %`} />
        <Stat label={columns.maxDistKm} value={`${props.max_dist_km.toFixed(1)} km`} />
        <Stat label={columns.overlapPct} value={`${Math.round(props.overlap_pct)} %`} />
      </dl>

      <p className="w-full text-xs text-muted-foreground sm:w-auto">
        Smyčka: cíl je stejný jako start. Čísla na trase jsou kilometry.
      </p>

      <a
        href={routeGpxUrl(props.id)}
        download
        className={`${buttonVariants({ size: "sm" })} sm:ml-auto`}
      >
        <Download className="size-3.5" aria-hidden="true" />
        <span>Stáhnout GPX</span>
      </a>
    </div>
  )
}
