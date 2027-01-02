import { Check, Download, Footprints, Pencil, X } from "lucide-react"
import { useState } from "react"
import { toast } from "sonner"
import { PROFILE_COLORS } from "@/components/map"
import { Button, buttonVariants, Input } from "@ui"
import { routeGpxUrl, type RouteFeature, type RouteSummary, type RouteVerdict } from "@/lib/api"
import { useChooseRouteMutation, usePublicMode, useRenameRouteMutation } from "@/lib/queries"
import { AI_REVIEW_COPY } from "../aiReviewCopy"
import { formatScore } from "../aiScore"
import { RESULTS_COPY } from "../copy"
import { RunRouteDialog } from "./RunRouteDialog"

interface SelectedRouteBarProps {
  route: RouteFeature | null
  registryRoute?: RouteSummary
  aiVerdict?: RouteVerdict
}

function Stat({
  label,
  value,
  note,
  noteTitle,
}: {
  label: string
  value: string
  note?: string
  noteTitle?: string
}) {
  return (
    <div className="flex gap-1">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="font-medium tabular-nums">
        {value}
        {note ? (
          <>
            {" "}
            <span className="font-normal text-muted-foreground" title={noteTitle}>
              ({note})
            </span>
          </>
        ) : null}
      </dd>
    </div>
  )
}

/** Downloads the GPX without leaving the page, so the dialog can open right after. */
function downloadGpx(routeId: string) {
  const link = document.createElement("a")
  link.href = routeGpxUrl(routeId)
  link.download = `${routeId}.gpx`
  document.body.appendChild(link)
  link.click()
  link.remove()
}

export function SelectedRouteBar({ route, registryRoute, aiVerdict }: SelectedRouteBarProps) {
  const copy = RESULTS_COPY.selected
  const [isRenaming, setIsRenaming] = useState(false)
  const [draftTitle, setDraftTitle] = useState("")
  const [dialogOpen, setDialogOpen] = useState(false)
  const chooseRoute = useChooseRouteMutation()
  const isPublic = usePublicMode()
  const renameRoute = useRenameRouteMutation()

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
  const title = registryRoute?.display_title ?? props.title ?? null
  const code = registryRoute?.code ?? props.code ?? null

  const handleRun = async () => {
    try {
      await chooseRoute.mutateAsync(props.id)
      downloadGpx(props.id)
      setDialogOpen(true)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : copy.chooseFailed)
    }
  }

  const handleRename = async () => {
    const cleaned = draftTitle.trim()
    try {
      await renameRoute.mutateAsync({ routeId: props.id, userTitle: cleaned || null })
      setIsRenaming(false)
    } catch (err) {
      toast.error(err instanceof Error ? err.message : copy.renameFailed)
    }
  }

  return (
    <div
      className="flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border bg-card p-3"
      style={{ borderLeft: `4px solid ${color}` }}
      aria-live="polite"
    >
      <div className="flex min-w-0 items-center gap-2">
        <span
          className="inline-block size-2.5 rounded-full"
          style={{ backgroundColor: color }}
          aria-hidden="true"
        />
        {isRenaming ? (
          <div className="flex items-center gap-1">
            <Input
              aria-label={copy.renameLabel}
              value={draftTitle}
              autoFocus
              className="h-8 w-48"
              onChange={(event) => setDraftTitle(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") void handleRename()
                if (event.key === "Escape") setIsRenaming(false)
              }}
            />
            <Button
              type="button"
              size="icon"
              variant="ghost"
              aria-label={copy.renameSave}
              onClick={() => void handleRename()}
            >
              <Check className="size-4" aria-hidden="true" />
            </Button>
            <Button
              type="button"
              size="icon"
              variant="ghost"
              aria-label={copy.renameCancel}
              onClick={() => setIsRenaming(false)}
            >
              <X className="size-4" aria-hidden="true" />
            </Button>
          </div>
        ) : (
          <>
            <span className="truncate font-semibold">
              {title ?? RESULTS_COPY.profiles[props.profile]}
            </span>
            {code ? (
              <span className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">{code}</span>
            ) : null}
            <Button
              type="button"
              size="icon"
              variant="ghost"
              aria-label={copy.renameOpen}
              onClick={() => {
                setDraftTitle(registryRoute?.user_title ?? title ?? "")
                setIsRenaming(true)
              }}
            >
              <Pencil className="size-3.5" aria-hidden="true" />
            </Button>
          </>
        )}
        <span className="font-mono text-base font-bold tabular-nums">
          {props.length_km.toFixed(1)} km
        </span>
      </div>

      <dl className="flex flex-wrap gap-x-4 gap-y-1 text-xs">
        <Stat label={columns.greenPct} value={`${Math.round(props.green_pct)} %`} />
        <Stat label={columns.unpavedPct} value={`${Math.round(props.unpaved_pct)} %`} />
        <Stat label={columns.maxDistKm} value={`${props.max_dist_km.toFixed(1)} km`} />
        <Stat label={columns.overlapPct} value={`${Math.round(props.overlap_pct)} %`} />
        {props.ascent_m != null ? (
          <Stat label={columns.ascentM} value={`${Math.round(props.ascent_m)} m`} />
        ) : null}
        {props.narrowest_m != null ? (
          <Stat
            label={columns.narrowestM}
            value={`${props.narrowest_m.toFixed(1)} m`}
            note={
              (props.width_estimated_pct ?? 0) > 50 ? RESULTS_COPY.table.widthEstimated : undefined
            }
            noteTitle={RESULTS_COPY.table.widthEstimatedHint}
          />
        ) : null}
        {props.turns_per_km != null ? (
          <Stat
            label={columns.turnsPerKm}
            value={props.turns_per_km.toFixed(1)}
            note={
              props.sharp_turns_per_km != null
                ? RESULTS_COPY.table.sharpTurns(props.sharp_turns_per_km.toFixed(1))
                : undefined
            }
          />
        ) : null}
      </dl>

      <div className="w-full space-y-0.5 text-xs text-muted-foreground sm:w-auto">
        <p>Smyčka: cíl je stejný jako start. Čísla na trase jsou kilometry.</p>
        {props.crosses_border ? (
          <p className="font-medium text-foreground">{copy.crossesBorder(props.crosses_border)}</p>
        ) : null}
        {props.small_loops ? (
          <p className="font-medium text-amber-700 dark:text-amber-400">
            {copy.smallLoops(props.small_loops)}
          </p>
        ) : null}
        {props.expected_stop_s ? <p>{copy.expectedStop(props.expected_stop_s)}</p> : null}
        {props.learned_items_used ? <p>{copy.learnedItems(props.learned_items_used)}</p> : null}
        {aiVerdict ? (
          <p className="text-foreground">
            {AI_REVIEW_COPY.selectedLine(formatScore(aiVerdict.score), aiVerdict.verdict)}
          </p>
        ) : null}
      </div>

      <div className="flex w-full flex-wrap items-center gap-2 sm:ml-auto sm:w-auto">
        <a
          href={routeGpxUrl(props.id)}
          download
          className={buttonVariants({ size: "sm", variant: "outline" })}
        >
          <Download className="size-3.5" aria-hidden="true" />
          <span>Stáhnout GPX</span>
        </a>
        {isPublic ? null : (
          <Button type="button" size="sm" onClick={() => void handleRun()}>
            <Footprints className="size-3.5" aria-hidden="true" />
            <span>{chooseRoute.isPending ? copy.preparing : copy.runThisRoute}</span>
          </Button>
        )}
      </div>

      <RunRouteDialog routeId={props.id} open={dialogOpen} onOpenChange={setDialogOpen} />
    </div>
  )
}
