import { ArrowDown, ArrowUp, ArrowUpDown, Download, TriangleAlert } from "lucide-react"
import { useMemo, useState, type KeyboardEvent } from "react"
import { PROFILE_COLORS } from "@/components/map"
import { Badge } from "@/components/ui/badge"
import { buttonVariants } from "@/components/ui/button"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import { routeGpxUrl, type RouteFeature, type RouteVerdict } from "@/lib/api"
import { cn } from "@/lib/utils"
import type { RouteProfile } from "@/stores/ui"
import { AI_REVIEW_COPY } from "../aiReviewCopy"
import { formatScore, scoreClass } from "../aiScore"
import { RESULTS_COPY } from "../copy"

interface RouteRow {
  id: string
  profile: "mixed" | "nature" | "far"
  length_km: number
  green_pct: number
  unpaved_pct: number
  max_dist_km: number
  overlap_pct: number
  hotspots_used: number
  ascent_m?: number | null
  narrowest_m?: number | null
  width_estimated_pct?: number | null
  turns_per_km?: number | null
  sharp_turns_per_km?: number | null
  small_loops?: number | null
  ai_score?: number
}

interface RoutesTableProps {
  routes: RouteFeature[]
  visibleProfiles: RouteProfile[]
  selectedRouteId: string | null
  onSelectRoute: (routeId: string | null) => void
  /** The AI review's verdicts by route id; the AI column shows only when there are some. */
  aiVerdicts?: Map<string, RouteVerdict>
}

function SortIcon({ direction }: { direction: false | "asc" | "desc" }) {
  if (direction === "asc") {
    return <ArrowUp className="size-3.5" aria-hidden="true" />
  }
  if (direction === "desc") {
    return <ArrowDown className="size-3.5" aria-hidden="true" />
  }
  return <ArrowUpDown className="size-3.5 opacity-50" aria-hidden="true" />
}

type SortableColumn =
  | "profile"
  | "length_km"
  | "green_pct"
  | "unpaved_pct"
  | "max_dist_km"
  | "overlap_pct"
  | "hotspots_used"
  | "ascent_m"
  | "narrowest_m"
  | "turns_per_km"
  | "ai_score"

/** Columns that older jobs or unreviewed loops may lack. */
const OPTIONAL_COLUMNS = new Set<SortableColumn>([
  "ai_score",
  "ascent_m",
  "narrowest_m",
  "turns_per_km",
])

export function RoutesTable({
  routes,
  visibleProfiles,
  selectedRouteId,
  onSelectRoute,
  aiVerdicts,
}: RoutesTableProps) {
  const showAi = Boolean(aiVerdicts && aiVerdicts.size > 0)
  // Older jobs have no elevation: the column shows only when some loop has it.
  const showAscent = routes.some((route) => route.properties.ascent_m != null)
  const showNarrowest = routes.some((route) => route.properties.narrowest_m != null)
  const showTurns = routes.some((route) => route.properties.turns_per_km != null)
  const [sortKey, setSortKey] = useState<SortableColumn>("length_km")
  const [sortDesc, setSortDesc] = useState<boolean>(false)

  const handleSort = (column: SortableColumn) => {
    if (sortKey === column) {
      setSortDesc((prev) => !prev)
    } else {
      setSortKey(column)
      setSortDesc(false)
    }
  }

  const sortedRoutes = useMemo<RouteRow[]>(() => {
    const filtered = routes
      .filter((route) => visibleProfiles.includes(route.properties.profile))
      .map((route) => ({
        ...(route.properties as RouteRow),
        ai_score: aiVerdicts?.get(route.properties.id)?.score,
      }))

    return [...filtered].sort((a, b) => {
      // Loops without the value (unscored, or from older jobs) go last when sorting down.
      const optional = OPTIONAL_COLUMNS.has(sortKey)
      const valA = optional ? (a[sortKey] ?? -1) : a[sortKey]
      const valB = optional ? (b[sortKey] ?? -1) : b[sortKey]

      let cmp = 0
      if (typeof valA === "string" && typeof valB === "string") {
        cmp = valA.localeCompare(valB)
      } else if (typeof valA === "number" && typeof valB === "number") {
        cmp = valA - valB
      }
      return sortDesc ? -cmp : cmp
    })
  }, [routes, visibleProfiles, sortKey, sortDesc, aiVerdicts])

  const handleRowKeyDown = (
    event: KeyboardEvent<HTMLTableRowElement>,
    routeId: string,
    index: number,
  ) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault()
      onSelectRoute(routeId)
      return
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault()
      const nextIndex = index + (event.key === "ArrowDown" ? 1 : -1)
      const next = sortedRoutes[nextIndex]
      if (!next) return
      onSelectRoute(next.id)
      const sibling = event.currentTarget.parentElement?.children[nextIndex]
      if (sibling instanceof HTMLElement) sibling.focus()
    }
  }

  const renderSortHeader = (column: SortableColumn, label: string, hint?: string) => {
    const isSorted = sortKey === column
    const direction: false | "asc" | "desc" = isSorted ? (sortDesc ? "desc" : "asc") : false

    return (
      <TableHead>
        <button
          type="button"
          title={hint}
          onClick={() => handleSort(column)}
          className="inline-flex items-center gap-1 font-medium hover:text-foreground"
        >
          <span>{label}</span>
          <SortIcon direction={direction} />
        </button>
      </TableHead>
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{RESULTS_COPY.table.title}</CardTitle>
      </CardHeader>
      <CardContent>
        {sortedRoutes.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">
            {RESULTS_COPY.table.emptyFiltered}
          </p>
        ) : (
          <Table>
            <TableHeader>
              <TableRow>
                {renderSortHeader("profile", RESULTS_COPY.table.columns.profile)}
                {renderSortHeader("length_km", RESULTS_COPY.table.columns.lengthKm)}
                {renderSortHeader("green_pct", RESULTS_COPY.table.columns.greenPct)}
                {renderSortHeader("unpaved_pct", RESULTS_COPY.table.columns.unpavedPct)}
                {renderSortHeader("max_dist_km", RESULTS_COPY.table.columns.maxDistKm)}
                {renderSortHeader("overlap_pct", RESULTS_COPY.table.columns.overlapPct)}
                {showAscent
                  ? renderSortHeader("ascent_m", RESULTS_COPY.table.columns.ascentM)
                  : null}
                {showNarrowest
                  ? renderSortHeader(
                      "narrowest_m",
                      RESULTS_COPY.table.columns.narrowestM,
                      RESULTS_COPY.table.columnHints.narrowestM,
                    )
                  : null}
                {showTurns
                  ? renderSortHeader(
                      "turns_per_km",
                      RESULTS_COPY.table.columns.turnsPerKm,
                      RESULTS_COPY.table.columnHints.turnsPerKm,
                    )
                  : null}
                {renderSortHeader("hotspots_used", RESULTS_COPY.table.columns.hotspots)}
                {showAi ? renderSortHeader("ai_score", AI_REVIEW_COPY.tableColumn) : null}
                <TableHead>{RESULTS_COPY.table.columns.actions}</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {sortedRoutes.map((row, index) => {
                const routeId = row.id
                const isSelected = selectedRouteId === routeId
                return (
                  <TableRow
                    key={routeId}
                    data-state={isSelected ? "selected" : undefined}
                    aria-selected={isSelected}
                    tabIndex={0}
                    onClick={() => onSelectRoute(routeId)}
                    onKeyDown={(event) => handleRowKeyDown(event, routeId, index)}
                    className={cn(
                      "cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-ring/60",
                      isSelected && "bg-primary/10 hover:bg-primary/15",
                    )}
                  >
                    <TableCell
                      style={{
                        boxShadow: isSelected
                          ? `inset 4px 0 0 ${PROFILE_COLORS[row.profile]}`
                          : undefined,
                      }}
                    >
                      <Badge variant="outline" className="gap-1.5">
                        <span
                          className="inline-block size-2 rounded-full"
                          style={{ backgroundColor: PROFILE_COLORS[row.profile] }}
                        />
                        <span>{RESULTS_COPY.profiles[row.profile]}</span>
                      </Badge>
                      {row.small_loops ? (
                        <span
                          className="ml-1.5 inline-flex align-middle text-amber-700 dark:text-amber-400"
                          title={RESULTS_COPY.selected.smallLoops(row.small_loops)}
                        >
                          <TriangleAlert className="size-4" aria-hidden="true" />
                          <span className="sr-only">
                            {RESULTS_COPY.selected.smallLoops(row.small_loops)}
                          </span>
                        </span>
                      ) : null}
                    </TableCell>
                    <TableCell>
                      <span className="font-mono font-medium tabular-nums">
                        {row.length_km.toFixed(1)} km
                      </span>
                    </TableCell>
                    <TableCell>
                      <span className="tabular-nums">{Math.round(row.green_pct)} %</span>
                    </TableCell>
                    <TableCell>
                      <span className="tabular-nums">{Math.round(row.unpaved_pct)} %</span>
                    </TableCell>
                    <TableCell>
                      <span className="tabular-nums">{row.max_dist_km.toFixed(1)} km</span>
                    </TableCell>
                    <TableCell>
                      <span className="tabular-nums">{Math.round(row.overlap_pct)} %</span>
                    </TableCell>
                    {showAscent ? (
                      <TableCell>
                        <span className="tabular-nums">
                          {row.ascent_m != null ? `${Math.round(row.ascent_m)} m` : "–"}
                        </span>
                      </TableCell>
                    ) : null}
                    {showNarrowest ? (
                      <TableCell>
                        <span className="tabular-nums">
                          {row.narrowest_m != null ? `${row.narrowest_m.toFixed(1)} m` : "–"}
                        </span>
                        {(row.width_estimated_pct ?? 0) > 50 ? (
                          <span
                            className="ml-1 text-xs text-muted-foreground"
                            title={RESULTS_COPY.table.widthEstimatedHint}
                          >
                            ({RESULTS_COPY.table.widthEstimated})
                          </span>
                        ) : null}
                      </TableCell>
                    ) : null}
                    {showTurns ? (
                      <TableCell>
                        <span
                          className="tabular-nums"
                          title={
                            row.sharp_turns_per_km != null
                              ? RESULTS_COPY.table.sharpTurns(row.sharp_turns_per_km.toFixed(1))
                              : undefined
                          }
                        >
                          {row.turns_per_km != null ? row.turns_per_km.toFixed(1) : "–"}
                        </span>
                      </TableCell>
                    ) : null}
                    <TableCell>
                      <span className="tabular-nums">{row.hotspots_used}</span>
                    </TableCell>
                    {showAi ? (
                      <TableCell>
                        {row.ai_score !== undefined ? (
                          <span
                            className={cn(
                              "inline-flex min-w-9 justify-center rounded px-1.5 py-0.5 font-mono text-xs font-bold",
                              scoreClass(row.ai_score),
                            )}
                            title={AI_REVIEW_COPY.tableColumnHint}
                          >
                            {formatScore(row.ai_score)}
                          </span>
                        ) : (
                          <span className="text-muted-foreground">–</span>
                        )}
                      </TableCell>
                    ) : null}
                    <TableCell>
                      <a
                        href={routeGpxUrl(row.id)}
                        download
                        onClick={(event) => event.stopPropagation()}
                        className={buttonVariants({ variant: "outline", size: "sm" })}
                      >
                        <Download className="size-3.5" aria-hidden="true" />
                        <span>{RESULTS_COPY.table.downloadGpx}</span>
                      </a>
                    </TableCell>
                  </TableRow>
                )
              })}
            </TableBody>
          </Table>
        )}
      </CardContent>
    </Card>
  )
}
