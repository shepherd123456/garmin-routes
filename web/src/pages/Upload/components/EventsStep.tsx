import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Label } from "@/components/ui/label"
import { Switch } from "@/components/ui/switch"
import { RunMap } from "@/components/RunMap"
import type { EventUpdate, RunDetail } from "@/lib/api"
import {
  ANSWER_LABELS,
  answerToUpdate,
  answersForKind,
  eventTitle,
  type AnswerId,
} from "@/lib/runs"
import { UPLOAD_COPY } from "../copy"

export interface EventsResult {
  answered: number
  skipped: number
}

interface EventsStepProps {
  run: RunDetail
  /** The events to ask about, in order; fixed when the step starts so answers do not reshuffle it. */
  questionIds: number[]
  onAnswer: (eventId: number, body: EventUpdate) => Promise<unknown>
  onFinish: (result: EventsResult) => void
}

export function EventsStep({ run, questionIds, onAnswer, onFinish }: EventsStepProps) {
  const copy = UPLOAD_COPY.events
  const [index, setIndex] = useState(0)
  const [counts, setCounts] = useState<EventsResult>({ answered: 0, skipped: 0 })
  const [occasionally, setOccasionally] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const event = run.events.find((item) => item.id === questionIds[index])
  if (!event) return null

  const advance = (next: EventsResult) => {
    setCounts(next)
    setOccasionally(false)
    setError(null)
    if (index + 1 >= questionIds.length) {
      onFinish(next)
    } else {
      setIndex(index + 1)
    }
  }

  const answer = async (id: AnswerId) => {
    setBusy(true)
    setError(null)
    try {
      await onAnswer(event.id, answerToUpdate(id, occasionally))
      advance({ ...counts, answered: counts.answered + 1 })
    } catch {
      setError(copy.saveFailed)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Card>
      <CardContent className="space-y-4 pt-6">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="text-lg font-semibold">{copy.title}</h2>
          <span className="text-sm text-muted-foreground">
            {copy.counter(index + 1, questionIds.length)}
          </span>
        </div>

        <RunMap
          plan={run.plan}
          actual={run.actual}
          events={run.events}
          activeEventId={event.id}
          className="h-64"
        />

        <p className="font-medium" data-testid="event-question">
          {eventTitle(event)}
        </p>

        <div className="flex flex-wrap gap-2">
          {answersForKind(event.kind).map((id) => (
            <Button
              key={id}
              type="button"
              variant="outline"
              disabled={busy}
              onClick={() => void answer(id)}
            >
              {ANSWER_LABELS[id]}
            </Button>
          ))}
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Switch
              id="occasionally"
              checked={occasionally}
              onCheckedChange={setOccasionally}
              disabled={busy}
            />
            <div>
              <Label htmlFor="occasionally">{copy.occasionally}</Label>
              <p className="text-xs text-muted-foreground">{copy.occasionallyHelp}</p>
            </div>
          </div>
          <Button
            type="button"
            variant="ghost"
            disabled={busy}
            onClick={() => advance({ ...counts, skipped: counts.skipped + 1 })}
          >
            {copy.skip}
          </Button>
        </div>

        {error ? (
          <p role="alert" className="text-sm text-destructive">
            {error}
          </p>
        ) : null}
      </CardContent>
    </Card>
  )
}
