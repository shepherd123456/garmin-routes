import { Ban, GraduationCap, Upload } from "lucide-react"
import { useMemo } from "react"
import { Link } from "react-router"
import { toast } from "sonner"
import { OverlayMap, type OverlayMarker } from "@/components/map"
import { Button, buttonVariants } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table"
import type { LearnedItem } from "@/lib/api"
import {
  useDeleteLearnedMutation,
  useLearnedQuery,
  useLearningReportQuery,
  useSetLearnedEnabledMutation,
} from "@/lib/queries"
import { useUiStore } from "@/stores/ui"
import { LEARNED_COLORS, LEARNED_COPY } from "./copy"

function placeOf(item: LearnedItem): string {
  return `${item.lat.toFixed(4)}, ${item.lon.toFixed(4)}`
}

function dateOf(iso: string | null | undefined): string {
  if (!iso) return "–"
  const date = new Date(iso)
  return Number.isNaN(date.getTime())
    ? "–"
    : date.toLocaleDateString("cs-CZ", { day: "numeric", month: "numeric", year: "numeric" })
}

function markerFor(item: LearnedItem): OverlayMarker {
  const color = item.disabled ? LEARNED_COLORS.disabled : LEARNED_COLORS[item.kind]
  const title = `${LEARNED_COPY.kinds[item.kind]} · ${placeOf(item)}`
  if (item.kind === "stop") {
    return {
      id: item.id,
      lat: item.lat,
      lon: item.lon,
      color,
      text: item.seconds !== null && item.seconds !== undefined ? `${Math.round(item.seconds)} s` : "",
      title,
    }
  }
  if (item.kind === "blocked") {
    return {
      id: item.id,
      lat: item.lat,
      lon: item.lon,
      color,
      icon: <Ban className="size-3" aria-hidden="true" />,
      title,
    }
  }
  return { id: item.id, lat: item.lat, lon: item.lon, color, text: item.kind === "junction" ? "?" : "", title }
}

export function LearnedPage() {
  const useLearning = useUiStore((state) => state.useLearning)
  const setUseLearning = useUiStore((state) => state.setUseLearning)
  const learnedQuery = useLearnedQuery()
  const reportQuery = useLearningReportQuery()
  const report = reportQuery.data
  const setEnabled = useSetLearnedEnabledMutation()
  const remove = useDeleteLearnedMutation()

  const items = useMemo(() => learnedQuery.data ?? [], [learnedQuery.data])
  const markers = useMemo(() => items.map(markerFor), [items])

  const fail = () => toast.error(LEARNED_COPY.actionFailed)

  const renderBody = () => {
    if (learnedQuery.isLoading && !learnedQuery.data) {
      return <div className="h-64 animate-pulse rounded-xl border bg-muted/40" />
    }
    if (learnedQuery.error) {
      return (
        <Card>
          <CardContent className="space-y-3 pt-6 text-sm">
            <p role="alert">{LEARNED_COPY.loadFailed}</p>
            <Button type="button" variant="outline" onClick={() => void learnedQuery.refetch()}>
              Zkusit znovu
            </Button>
          </CardContent>
        </Card>
      )
    }
    if (items.length === 0) {
      return (
        <Card>
          <CardContent className="space-y-3 pt-6">
            <p className="flex items-center gap-2 font-semibold">
              <GraduationCap className="size-5 text-primary" aria-hidden="true" />
              {LEARNED_COPY.empty.title}
            </p>
            <p className="text-sm text-muted-foreground">{LEARNED_COPY.empty.body}</p>
            <Link to="/upload" className={buttonVariants({ size: "sm" })}>
              <Upload className="size-4" aria-hidden="true" />
              <span>{LEARNED_COPY.empty.action}</span>
            </Link>
          </CardContent>
        </Card>
      )
    }

    const table = LEARNED_COPY.table
    return (
      <details className="space-y-4">
        <summary className="cursor-pointer text-sm font-medium">{LEARNED_COPY.report.details}</summary>
        <section className="space-y-2">
          <h2 className="text-lg font-semibold">{LEARNED_COPY.map}</h2>
          <OverlayMap markers={markers} className="h-96" />
        </section>

        <Card>
          <CardContent className="pt-4">
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>{table.kind}</TableHead>
                  <TableHead>{table.place}</TableHead>
                  <TableHead>{table.strength}</TableHead>
                  <TableHead>{table.runs}</TableHead>
                  <TableHead>{table.date}</TableHead>
                  <TableHead className="text-right">{table.actions}</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {items.map((item) => (
                  <TableRow
                    key={item.id}
                    data-testid={`learned-row-${item.id}`}
                    className={item.disabled ? "opacity-60" : undefined}
                  >
                    <TableCell>
                      {LEARNED_COPY.kinds[item.kind]}
                      {item.kind === "stop" && item.seconds != null
                        ? ` · ${Math.round(item.seconds)} s`
                        : ""}
                      {item.disabled ? ` (${table.off})` : ""}
                    </TableCell>
                    <TableCell className="font-mono text-xs">{placeOf(item)}</TableCell>
                    <TableCell>{Math.round(item.strength * 100)} %</TableCell>
                    <TableCell>{item.runs}</TableCell>
                    <TableCell>{dateOf(item.last_seen)}</TableCell>
                    <TableCell>
                      <div className="flex justify-end gap-2">
                        <Button
                          type="button"
                          size="sm"
                          variant="outline"
                          disabled={setEnabled.isPending}
                          onClick={() =>
                            setEnabled.mutate(
                              { itemId: item.id, enabled: item.disabled },
                              { onError: fail },
                            )
                          }
                        >
                          {item.disabled ? table.enable : table.disable}
                        </Button>
                        <Button
                          type="button"
                          size="sm"
                          variant="ghost"
                          disabled={remove.isPending}
                          onClick={() => remove.mutate(item.id, { onError: fail })}
                        >
                          {table.remove}
                        </Button>
                      </div>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </details>
    )
  }

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{LEARNED_COPY.pageTitle}</h1>
        <p className="text-sm text-muted-foreground">{LEARNED_COPY.subtitle}</p>
      </div>

      {report ? (
        <Card data-testid="learning-report">
          <CardContent className="space-y-2 pt-4 text-sm">
            <p className="font-semibold">{report.headline}</p>
            {report.avoid.length > 0 ? (
              <div>
                <p className="text-muted-foreground">{LEARNED_COPY.report.avoids}:</p>
                <ul className="list-disc pl-5">
                  {report.avoid.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {report.prefer.length > 0 ? (
              <div>
                <p className="text-muted-foreground">{LEARNED_COPY.report.prefers}:</p>
                <ul className="list-disc pl-5">
                  {report.prefer.map((line) => (
                    <li key={line}>{line}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {report.switched_off > 0 ? (
              <p className="text-muted-foreground">{LEARNED_COPY.report.off(report.switched_off)}</p>
            ) : null}
            <p className="text-muted-foreground">{report.next_step}</p>
          </CardContent>
        </Card>
      ) : null}

      <Card>
        <CardContent className="flex items-start gap-3 pt-4">
          <Switch id="use-learning" checked={useLearning} onCheckedChange={setUseLearning} />
          <div>
            <Label htmlFor="use-learning">{LEARNED_COPY.switchLabel}</Label>
            <p className="text-sm text-muted-foreground">{LEARNED_COPY.switchHelp}</p>
          </div>
        </CardContent>
      </Card>

      {renderBody()}
    </div>
  )
}

export default LearnedPage
