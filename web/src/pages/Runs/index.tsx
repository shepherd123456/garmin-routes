import { ArrowLeft } from "lucide-react"
import { useEffect, useMemo, useState } from "react"
import { Link, useParams } from "react-router"
import { toast } from "sonner"
import { RunMap } from "@/components/RunMap"
import { StarRating } from "@/components/StarRating"
import { Button, buttonVariants } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { ApiError, type MarkLabel, type RunDetail } from "@/lib/api"
import {
  queryKeys,
  useAiReviewEnabled,
  useDeleteMarkMutation,
  useLearnRunMutation,
  useMarkPlaceMutation,
  useRateRunMutation,
  useReanalyseRunMutation,
  useRoutesQuery,
  useRunQuery,
  useRunStatusQuery,
  useUpdateRunEventMutation,
} from "@/lib/queries"
import { answerOf, answerToUpdate } from "@/lib/runs"
import { useQueryClient } from "@tanstack/react-query"
import { RUN_COPY } from "./copy"
import { RunAiReviewCard } from "./components/RunAiReviewCard"
import { RunEventList, type EventChoice } from "./components/RunEventList"
import { RunSummaryCards } from "./components/RunSummaryCards"

const MARK_LABELS: readonly MarkLabel[] = ["liked", "unpleasant"]

function savedChoices(run: RunDetail): Record<number, EventChoice> {
  const result: Record<number, EventChoice> = {}
  for (const event of run.events) {
    result[event.id] = {
      answer: answerOf(event),
      occasionally: event.permanence === "occasional",
    }
  }
  return result
}

export function RunPage() {
  const { runId } = useParams<{ runId: string }>()
  const queryClient = useQueryClient()
  const runQuery = useRunQuery(runId)
  const aiEnabled = useAiReviewEnabled()
  const run = runQuery.data
  const routesQuery = useRoutesQuery()
  const updateEvent = useUpdateRunEventMutation()
  const learn = useLearnRunMutation()
  const reanalyse = useReanalyseRunMutation()
  const rate = useRateRunMutation()
  const markPlace = useMarkPlaceMutation()
  const deleteMark = useDeleteMarkMutation()
  const [marking, setMarking] = useState<MarkLabel | null>(null)

  const analysing = run !== undefined && run.state !== "done" && run.state !== "error"
  const statusQuery = useRunStatusQuery(runId, analysing)
  const statusState = statusQuery.data?.state
  useEffect(() => {
    if (analysing && (statusState === "done" || statusState === "error") && runId) {
      void queryClient.invalidateQueries({ queryKey: queryKeys.run(runId) })
    }
  }, [analysing, statusState, runId, queryClient])

  const [edits, setEdits] = useState<Record<number, EventChoice>>({})
  const [activeEventId, setActiveEventId] = useState<number | null>(null)
  const [saving, setSaving] = useState(false)

  const saved = useMemo(() => (run ? savedChoices(run) : {}), [run])
  const choices = useMemo(() => ({ ...saved, ...edits }), [saved, edits])

  const route = routesQuery.data?.find((item) => item.route_id === run?.route_id)

  const dirtyIds = useMemo(
    () =>
      Object.keys(edits)
        .map(Number)
        .filter((id) => {
          const before = saved[id]
          const after = edits[id]
          return (
            !before || before.answer !== after.answer || before.occasionally !== after.occasionally
          )
        }),
    [edits, saved],
  )

  const handleSave = async () => {
    if (!run) return
    if (dirtyIds.length === 0 && run.events.length === 0) {
      toast.info(RUN_COPY.nothingToSave)
      return
    }
    setSaving(true)
    try {
      for (const eventId of dirtyIds) {
        const choice = edits[eventId]
        if (!choice.answer) continue
        await updateEvent.mutateAsync({
          runId: run.id,
          eventId,
          body: answerToUpdate(choice.answer, choice.occasionally),
        })
      }
      await learn.mutateAsync(run.id)
      setEdits({})
      toast.success(RUN_COPY.saved)
    } catch {
      toast.error(RUN_COPY.saveFailed)
    } finally {
      setSaving(false)
    }
  }

  const backLink = (
    <Link to="/routes" className={buttonVariants({ variant: "ghost", size: "sm" })}>
      <ArrowLeft className="size-4" aria-hidden="true" />
      <span>{RUN_COPY.back}</span>
    </Link>
  )

  if (runQuery.isLoading) {
    return <div className="h-64 animate-pulse rounded-xl border bg-muted/40" />
  }

  if (runQuery.error || !run) {
    const missing = runQuery.error instanceof ApiError && runQuery.error.status === 404
    return (
      <div className="space-y-4">
        {backLink}
        <Card>
          <CardContent className="space-y-3 pt-6 text-sm">
            <p role="alert">{missing ? RUN_COPY.notFound : RUN_COPY.loadFailed}</p>
            {!missing ? (
              <Button type="button" variant="outline" onClick={() => void runQuery.refetch()}>
                Zkusit znovu
              </Button>
            ) : null}
          </CardContent>
        </Card>
      </div>
    )
  }

  const title = route?.display_title ?? RUN_COPY.untitled
  const startedAt = run.started_at ?? run.created_at
  const date = new Date(startedAt)
  const dateLabel = Number.isNaN(date.getTime())
    ? ""
    : date.toLocaleDateString("cs-CZ", {
        day: "numeric",
        month: "numeric",
        year: "numeric",
      })

  const reanalyseButton = (
    <div className="flex flex-wrap items-center gap-3 text-xs text-muted-foreground">
      <Button
        type="button"
        variant="outline"
        size="sm"
        disabled={reanalyse.isPending}
        onClick={() =>
          reanalyse.mutate(run.id, {
            onError: () => toast.error(RUN_COPY.reanalyseFailed),
          })
        }
      >
        {RUN_COPY.reanalyse}
      </Button>
      <span>{RUN_COPY.reanalyseHint}</span>
    </div>
  )

  return (
    <div className="space-y-6">
      {backLink}
      <div>
        <h1 className="text-2xl font-bold tracking-tight">{title}</h1>
        <p className="text-sm text-muted-foreground">
          {[route?.code, dateLabel, run.filename].filter(Boolean).join(" · ")}
        </p>
      </div>

      {run.state === "error" ? (
        <Card>
          <CardContent className="pt-6">
            <p role="alert" className="text-sm text-destructive">
              {run.error ?? RUN_COPY.analysisFailed}
            </p>
            <div className="mt-4">{reanalyseButton}</div>
          </CardContent>
        </Card>
      ) : analysing ? (
        <Card>
          <CardContent className="pt-6 text-sm" aria-live="polite">
            {statusQuery.data?.message || RUN_COPY.pending}
          </CardContent>
        </Card>
      ) : (
        <>
          {run.error ? (
            <p role="status" className="text-sm text-muted-foreground">
              {run.error}
            </p>
          ) : null}
          <div className="flex flex-wrap items-center gap-3">
            <span className="text-sm font-medium">{RUN_COPY.rating}</span>
            <StarRating
              label={RUN_COPY.rating}
              value={run.rating ?? null}
              disabled={rate.isPending}
              onChange={(rating) =>
                rate.mutate(
                  { runId: run.id, rating },
                  { onError: () => toast.error(RUN_COPY.ratingFailed) },
                )
              }
            />
            <span className="text-xs text-muted-foreground">{RUN_COPY.ratingHint}</span>
          </div>
          <RunSummaryCards run={run} plannedKm={route?.length_km ?? null} />

          {aiEnabled && run.state === "done" ? <RunAiReviewCard runId={run.id} /> : null}

          <section className="space-y-2">
            <h2 className="text-lg font-semibold">{RUN_COPY.map}</h2>
            {run.can_mark ? (
              <div
                className="flex flex-wrap items-center gap-2 text-sm"
                role="group"
                aria-label={RUN_COPY.marks.label}
              >
                <span className="font-medium">{RUN_COPY.marks.label}</span>
                {MARK_LABELS.map((label) => (
                  <Button
                    key={label}
                    type="button"
                    size="sm"
                    variant={marking === label ? "default" : "outline"}
                    aria-pressed={marking === label}
                    disabled={markPlace.isPending}
                    onClick={() => setMarking((current) => (current === label ? null : label))}
                  >
                    {RUN_COPY.marks.buttons[label]}
                  </Button>
                ))}
                <span className="text-xs text-muted-foreground" aria-live="polite">
                  {marking ? RUN_COPY.marks.clickHint : RUN_COPY.marks.hint}
                </span>
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">{RUN_COPY.marks.needsReanalysis}</p>
            )}
            <RunMap
              plan={run.plan}
              actual={run.actual}
              events={run.events}
              activeEventId={activeEventId}
              onEventClick={setActiveEventId}
              className="h-96"
              onMapClick={
                marking && !markPlace.isPending
                  ? (coord) =>
                      markPlace.mutate(
                        { runId: run.id, ...coord, label: marking },
                        {
                          onSuccess: () => {
                            setMarking(null)
                            toast.success(RUN_COPY.marks.added)
                          },
                          onError: (err) =>
                            toast.error(
                              err instanceof ApiError ? err.message : RUN_COPY.marks.failed,
                            ),
                        },
                      )
                  : undefined
              }
            />
          </section>

          <section className="space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-lg font-semibold">{RUN_COPY.events.title}</h2>
              <Button type="button" disabled={saving} onClick={() => void handleSave()}>
                {saving ? RUN_COPY.saving : RUN_COPY.save}
              </Button>
            </div>
            <RunEventList
              events={run.events}
              choices={choices}
              activeEventId={activeEventId}
              onSelect={setActiveEventId}
              onChange={(eventId, choice) =>
                setEdits((current) => ({ ...current, [eventId]: choice }))
              }
              onDeleteMark={(eventId) =>
                deleteMark.mutate(
                  { runId: run.id, eventId },
                  {
                    onSuccess: () => toast.success(RUN_COPY.marks.deleted),
                    onError: () => toast.error(RUN_COPY.marks.deleteFailed),
                  },
                )
              }
            />
          </section>
          {reanalyseButton}
        </>
      )}
    </div>
  )
}

export default RunPage
