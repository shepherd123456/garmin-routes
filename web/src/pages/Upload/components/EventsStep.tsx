import { useState } from "react"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { RunMap } from "@/components/RunMap"
import type { AnswerSuggestion, EventUpdate, RunDetail } from "@/lib/api"
import {
  ANSWER_LABELS,
  answerToUpdate,
  answersForKind,
  contextHint,
  eventTitle,
  eventWhen,
  labelName,
  type AnswerId,
} from "@/lib/runs"
import { cn } from "@/lib/utils"
import { UPLOAD_COPY } from "../copy"

export interface EventsResult {
  answered: number
  skipped: number
}

interface EventsStepProps {
  run: RunDetail
  /** The events to ask about, in order; fixed when the step starts so answers do not reshuffle it. */
  questionIds: number[]
  /** How many places the analysis found in all; the wizard asks about the top few. */
  totalFound: number
  onAnswer: (eventId: number, body: EventUpdate) => Promise<unknown>
  /** Asks the language model about an own note; absent when none is configured. */
  onSuggest?: (eventId: number, note: string) => Promise<AnswerSuggestion>
  onFinish: (result: EventsResult) => void
}

export function EventsStep({
  run,
  questionIds,
  totalFound,
  onAnswer,
  onSuggest,
  onFinish,
}: EventsStepProps) {
  const copy = UPLOAD_COPY.events
  const [index, setIndex] = useState(0)
  const [counts, setCounts] = useState<EventsResult>({ answered: 0, skipped: 0 })
  const [occasionally, setOccasionally] = useState(false)
  const [writingOwn, setWritingOwn] = useState(false)
  const [note, setNote] = useState("")
  const [wholeRun, setWholeRun] = useState(false)
  const [suggestion, setSuggestion] = useState<(AnswerSuggestion & { note: string }) | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)

  const event = run.events.find((item) => item.id === questionIds[index])
  if (!event) return null

  const advance = (next: EventsResult) => {
    setCounts(next)
    setOccasionally(false)
    setWritingOwn(false)
    setNote("")
    setSuggestion(null)
    setWholeRun(false)
    setError(null)
    if (index + 1 >= questionIds.length) {
      onFinish(next)
    } else {
      setIndex(index + 1)
    }
  }

  const answer = async (id: AnswerId, ownNote?: string) => {
    setBusy(true)
    setError(null)
    try {
      await onAnswer(event.id, answerToUpdate(id, occasionally, ownNote))
      advance({ ...counts, answered: counts.answered + 1 })
    } catch {
      setError(copy.saveFailed)
    } finally {
      setBusy(false)
    }
  }

  // The own note is saved first (so it is never lost); then the model may suggest an answer.
  const saveOwnNote = async () => {
    const text = note.trim()
    setBusy(true)
    setError(null)
    try {
      await onAnswer(event.id, answerToUpdate("other", false, text))
    } catch {
      setError(copy.saveFailed)
      setBusy(false)
      return
    }
    let suggested: AnswerSuggestion | null = null
    if (onSuggest && text) {
      try {
        suggested = await onSuggest(event.id, text)
      } catch {
        suggested = null // no model, no answer, no problem: the note is already saved
      }
    }
    setBusy(false)
    if (suggested && suggested.label !== "ignore") {
      setSuggestion({ ...suggested, note: text })
    } else {
      advance({ ...counts, answered: counts.answered + 1 })
    }
  }

  const acceptSuggestion = async () => {
    if (!suggestion) return
    setBusy(true)
    setError(null)
    try {
      await onAnswer(event.id, {
        label: suggestion.label,
        permanence: suggestion.permanence ?? "permanent",
        confirmed: true,
        note: suggestion.note,
      })
      advance({ ...counts, answered: counts.answered + 1 })
    } catch {
      setError(copy.saveFailed)
    } finally {
      setBusy(false)
    }
  }

  const hint = contextHint(event.context)

  return (
    <Card>
      <CardContent className="space-y-4 pt-6">
        <div className="flex items-baseline justify-between gap-2">
          <h2 className="text-lg font-semibold">{copy.title}</h2>
          <span className="text-sm text-muted-foreground">
            {copy.counter(index + 1, questionIds.length)}
          </span>
        </div>

        {index === 0 ? (
          <div className="rounded-lg bg-muted/60 p-3 text-sm" data-testid="events-intro">
            <p className="font-medium">{copy.introTitle}</p>
            <p className="mt-1 text-muted-foreground">{copy.introBody}</p>
            {totalFound > questionIds.length ? (
              <p className="mt-1 text-muted-foreground">
                {copy.introLimited(questionIds.length, totalFound)}
              </p>
            ) : null}
          </div>
        ) : null}

        <div className="space-y-2">
          <RunMap
            plan={run.plan}
            actual={run.actual}
            events={[event]}
            activeEventId={event.id}
            focus={wholeRun ? null : { lat: event.lat, lon: event.lon, zoom: 17 }}
            className="h-64"
          />
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-muted-foreground">
            <span>{copy.mapHint}</span>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={() => setWholeRun((value) => !value)}
            >
              {wholeRun ? copy.showThisSpot : copy.showWholeRun}
            </Button>
          </div>
        </div>

        <div className="space-y-1">
          <p className="font-medium" data-testid="event-question">
            {eventTitle(event)}
          </p>
          <p className="text-sm text-muted-foreground" data-testid="event-when">
            {eventWhen(event)}
            {hint ? ` · ${hint}` : ""}
          </p>
        </div>

        {suggestion ? (
          <div className="space-y-3 rounded-lg border p-3" data-testid="suggestion">
            <p className="text-sm font-medium">{copy.suggestTitle}</p>
            <p className="text-sm">{suggestion.summary}</p>
            <p className="text-sm text-muted-foreground">
              {copy.suggestRemember}: <strong>{labelName(suggestion.label)}</strong> (
              {suggestion.permanence === "occasional"
                ? copy.suggestOccasional
                : copy.suggestPermanent}
              )
            </p>
            <p className="text-xs text-muted-foreground">{copy.suggestLowTrust}</p>
            <div className="flex gap-2">
              <Button type="button" disabled={busy} onClick={() => void acceptSuggestion()}>
                {copy.suggestYes}
              </Button>
              <Button
                type="button"
                variant="ghost"
                disabled={busy}
                onClick={() => advance({ ...counts, answered: counts.answered + 1 })}
              >
                {copy.suggestNo}
              </Button>
            </div>
          </div>
        ) : writingOwn ? (
          <div className="space-y-2">
            <p className="text-sm font-medium">{copy.otherTitle}</p>
            <Input
              value={note}
              maxLength={200}
              placeholder={copy.otherPlaceholder}
              aria-label={copy.otherTitle}
              disabled={busy}
              onChange={(e) => setNote(e.target.value)}
            />
            <p className="text-xs text-muted-foreground">
              {onSuggest ? copy.otherHelpWithModel : copy.otherHelp}
            </p>
            <div className="flex items-center gap-2">
              <Button type="button" disabled={busy} onClick={() => void saveOwnNote()}>
                {copy.otherSave}
              </Button>
              {busy && onSuggest ? (
                <span className="text-xs text-muted-foreground">{copy.thinking}</span>
              ) : null}
              <Button
                type="button"
                variant="ghost"
                disabled={busy}
                onClick={() => setWritingOwn(false)}
              >
                {copy.otherBack}
              </Button>
            </div>
          </div>
        ) : (
          <>
            <div className="flex flex-wrap gap-2">
              {answersForKind(event.kind).map((id) =>
                id === "other" ? (
                  <Button
                    key={id}
                    type="button"
                    variant="outline"
                    disabled={busy}
                    onClick={() => setWritingOwn(true)}
                  >
                    {ANSWER_LABELS[id]}
                  </Button>
                ) : (
                  <Button
                    key={id}
                    type="button"
                    variant="outline"
                    disabled={busy}
                    onClick={() => void answer(id)}
                  >
                    {ANSWER_LABELS[id]}
                  </Button>
                ),
              )}
            </div>

            <div className="space-y-1.5" role="group" aria-label={copy.repeatLabel}>
              <p className="text-sm font-medium">{copy.repeatLabel}</p>
              <div className="inline-flex rounded-lg border p-0.5">
                {(
                  [
                    [false, copy.repeatYes],
                    [true, copy.repeatNo],
                  ] as const
                ).map(([value, label]) => (
                  <button
                    key={label}
                    type="button"
                    aria-pressed={occasionally === value}
                    disabled={busy}
                    onClick={() => setOccasionally(value)}
                    className={cn(
                      "rounded-md px-3 py-1 text-sm transition-colors",
                      occasionally === value
                        ? "bg-primary text-primary-foreground"
                        : "text-muted-foreground hover:bg-accent",
                    )}
                  >
                    {label}
                  </button>
                ))}
              </div>
              <p className="text-xs text-muted-foreground">{copy.repeatHelp}</p>
            </div>
          </>
        )}

        <div className="flex justify-end">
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
