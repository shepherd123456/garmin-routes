import type { EventLabel, RunEvent, EventUpdate } from "./api"

/** One-tap answers to "what happened here?". `fine` and `stopped` both mean "ignore". */
export type AnswerId =
  | "traffic_light"
  | "level_crossing"
  | "stopped"
  | "blocked"
  | "unpleasant"
  | "confusing_junction"
  | "other"
  | "fine"

export const ANSWER_LABELS: Record<AnswerId, string> = {
  traffic_light: "Semafor nebo přechod",
  level_crossing: "Železniční přejezd",
  stopped: "Jen jsem se zastavil",
  blocked: "Neprůchodné nebo zavřené",
  unpleasant: "Nepříjemný povrch",
  confusing_junction: "Nevěděl jsem kudy",
  other: "Něco jiného…",
  fine: "V pořádku",
}

const ANSWER_TO_LABEL: Record<AnswerId, EventLabel> = {
  traffic_light: "traffic_light",
  level_crossing: "level_crossing",
  stopped: "ignore",
  blocked: "blocked",
  unpleasant: "unpleasant",
  confusing_junction: "confusing_junction",
  other: "ignore", // the runner's own words are kept as a note; nothing is learned from them
  fine: "ignore",
}

const DEVIATION_KINDS = ["skipped_segment", "detour", "reversed"]

/** The answers that make sense for an event; the order is the order of the buttons. */
export function answersForKind(kind: string): AnswerId[] {
  if (kind === "stop") {
    return ["traffic_light", "level_crossing", "stopped", "confusing_junction", "blocked", "other"]
  }
  if (DEVIATION_KINDS.includes(kind)) {
    return ["blocked", "unpleasant", "confusing_junction", "fine", "other"]
  }
  if (kind === "slow_segment") return ["unpleasant", "blocked", "fine", "other"]
  return ["fine", "other"]
}

/**
 * The PATCH body for an answer. "Only this time" (a train on the crossing, roadworks) makes the
 * label occasional, which the planner counts for less; a note is the runner's own words.
 */
export function answerToUpdate(
  answer: AnswerId,
  occasionally: boolean,
  note?: string,
): EventUpdate {
  const label = ANSWER_TO_LABEL[answer]
  const update: EventUpdate = {
    label,
    confirmed: true,
    permanence: label === "ignore" ? null : occasionally ? "occasional" : "permanent",
  }
  const cleaned = note?.trim()
  if (cleaned) update.note = cleaned
  return update
}

const CONTEXT_HINTS: Record<string, string> = {
  traffic_signals: "V mapě je tu poblíž semafor.",
  crossing: "V mapě je tu poblíž přechod pro chodce.",
  level_crossing: "V mapě je tu poblíž železniční přejezd.",
  stop: "V mapě je tu poblíž značka Stop.",
}

/** What the map knows about the spot, in words; null when there is nothing worth saying. */
export function contextHint(context: string | null | undefined): string | null {
  return context ? (CONTEXT_HINTS[context] ?? null) : null
}

/** Where in the run an event happened, in the time the watch showed. */
export function eventWhen(event: Pick<RunEvent, "t_s">): string {
  return `Po ${formatDuration(event.t_s)} od startu`
}

/** Which answer a saved event carries, or null while it is unanswered. */
export function answerOf(event: Pick<RunEvent, "kind" | "label" | "confirmed">): AnswerId | null {
  if (!event.label) return null
  if (event.label === "ignore") return event.kind === "stop" ? "stopped" : "fine"
  const match = (Object.keys(ANSWER_TO_LABEL) as AnswerId[]).find(
    (id) => ANSWER_TO_LABEL[id] === event.label,
  )
  return match ?? null
}

export function eventTitle(event: Pick<RunEvent, "kind" | "magnitude">): string {
  switch (event.kind) {
    case "stop":
      return `Tady jsi stál ${Math.round(event.magnitude)} s. Co to bylo?`
    case "skipped_segment":
      return "Tady jsi nešel po plánované trase. Proč?"
    case "detour":
      return "Tady ses odchýlil od trasy. Proč?"
    case "reversed":
      return "Tady ses otočil. Proč?"
    case "slow_segment":
      return "Tady jsi výrazně zpomalil. Proč?"
    default:
      return "Co se tady stalo?"
  }
}

export const EVENT_KIND_LABELS: Record<string, string> = {
  stop: "Zastavení",
  skipped_segment: "Vynechaný úsek",
  detour: "Odbočka z trasy",
  reversed: "Otočení",
  slow_segment: "Zpomalení",
}

export const EVENT_KIND_COLORS: Record<string, string> = {
  stop: "#dc2626",
  skipped_segment: "#d97706",
  detour: "#d97706",
  reversed: "#7c3aed",
  slow_segment: "#ea580c",
}

export function eventKindLabel(kind: string): string {
  return EVENT_KIND_LABELS[kind] ?? kind
}

export function eventKindColor(kind: string): string {
  return EVENT_KIND_COLORS[kind] ?? "#64748b"
}

/** Events that need the runner's opinion first: the strongest, the longest stops first. */
export function eventsToAsk(events: readonly RunEvent[]): RunEvent[] {
  return events.filter((event) => !event.confirmed && !event.label)
}

export function metricNumber(
  metrics: Record<string, unknown> | null | undefined,
  key: string,
): number | null {
  const value = metrics?.[key]
  return typeof value === "number" && Number.isFinite(value) ? value : null
}

export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return "–"
  const total = Math.max(0, Math.round(seconds))
  const h = Math.floor(total / 3600)
  const m = Math.floor((total % 3600) / 60)
  const s = total % 60
  const pad = (n: number) => String(n).padStart(2, "0")
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`
}

export function formatKm(km: number | null | undefined, digits = 1): string {
  if (km === null || km === undefined || !Number.isFinite(km)) return "–"
  return `${km.toFixed(digits).replace(".", ",")} km`
}

export function formatPercent(value: number | null | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "–"
  return `${Math.round(value)} %`
}
