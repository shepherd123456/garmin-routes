import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Switch } from "@/components/ui/switch"
import type { RunEvent } from "@/lib/api"
import {
  ANSWER_LABELS,
  MARK_KIND,
  answersForKind,
  eventKindColor,
  eventKindLabel,
  type AnswerId,
} from "@/lib/runs"
import { cn } from "@/lib/utils"
import { RUN_COPY } from "../copy"

export interface EventChoice {
  answer: AnswerId | null
  occasionally: boolean
}

interface RunEventListProps {
  events: readonly RunEvent[]
  choices: Record<number, EventChoice>
  activeEventId: number | null
  onSelect: (eventId: number) => void
  onChange: (eventId: number, choice: EventChoice) => void
  /** Take back a place the runner marked on the map. */
  onDeleteMark?: (eventId: number) => void
}

export function RunEventList({
  events,
  choices,
  activeEventId,
  onSelect,
  onChange,
  onDeleteMark,
}: RunEventListProps) {
  const copy = RUN_COPY.events

  if (events.length === 0) {
    return <p className="text-sm text-muted-foreground">{copy.empty}</p>
  }

  return (
    <ul className="space-y-2">
      {events.map((event) => {
        const choice = choices[event.id] ?? {
          answer: null,
          occasionally: false,
        }
        const offered = answersForKind(event.kind, true)
        const ignored = choice.answer === "stopped" || choice.answer === "fine"
        const isMark = event.kind === MARK_KIND
        return (
          <li key={event.id} data-testid={`run-event-${event.id}`}>
            <Card className={cn(event.id === activeEventId && "ring-2 ring-primary")}>
              <CardContent className="space-y-2 pt-4">
                <button
                  type="button"
                  className="flex w-full items-center gap-2 text-left"
                  onClick={() => onSelect(event.id)}
                >
                  <span
                    className="inline-block size-3 shrink-0 rounded-full"
                    style={{ backgroundColor: eventKindColor(event.kind) }}
                    aria-hidden="true"
                  />
                  <span className="font-medium">
                    {eventKindLabel(event.kind)}
                    {event.kind === "stop" ? ` · ${Math.round(event.magnitude)} s` : ""}
                    {event.extra?.kept_from_earlier ? (
                      <span className="block text-xs font-normal text-muted-foreground">
                        {copy.keptFromEarlier}
                      </span>
                    ) : null}
                  </span>
                  <span className="ml-auto text-xs text-muted-foreground">
                    {choice.answer ? ANSWER_LABELS[choice.answer] : copy.unanswered}
                  </span>
                </button>

                <div className="flex flex-wrap items-center gap-2">
                  {offered.map((id) => (
                    <Button
                      key={id}
                      type="button"
                      size="sm"
                      variant={choice.answer === id ? "default" : "outline"}
                      aria-pressed={choice.answer === id}
                      onClick={() => onChange(event.id, { ...choice, answer: id })}
                    >
                      {ANSWER_LABELS[id]}
                    </Button>
                  ))}
                  {isMark && onDeleteMark ? (
                    <Button
                      type="button"
                      size="sm"
                      variant="ghost"
                      className="ml-auto"
                      onClick={() => onDeleteMark(event.id)}
                    >
                      {copy.deleteMark}
                    </Button>
                  ) : null}
                  {choice.answer && !ignored && !isMark ? (
                    <label className="ml-auto flex items-center gap-2 text-xs">
                      <Switch
                        size="sm"
                        checked={choice.occasionally}
                        onCheckedChange={(checked) =>
                          onChange(event.id, {
                            ...choice,
                            occasionally: checked,
                          })
                        }
                      />
                      {copy.occasionally}
                    </label>
                  ) : null}
                </div>
              </CardContent>
            </Card>
          </li>
        )
      })}
    </ul>
  )
}
