import { describe, expect, it } from "vitest"
import {
  answerOf,
  answerToUpdate,
  answersForKind,
  contextHint,
  eventWhen,
  eventsToAsk,
  formatDuration,
  formatKm,
  metricNumber,
  type AnswerId,
} from "./runs"

describe("answers", () => {
  it("turns an answer into the PATCH body", () => {
    expect(answerToUpdate("traffic_light", false)).toEqual({
      label: "traffic_light",
      confirmed: true,
      permanence: "permanent",
    })
    expect(answerToUpdate("blocked", true)).toEqual({
      label: "blocked",
      confirmed: true,
      permanence: "occasional",
    })
    expect(answerToUpdate("stopped", true)).toEqual({
      label: "ignore",
      confirmed: true,
      permanence: null,
    })
  })

  it("reads a saved label back as the answer of that kind of event", () => {
    expect(answerOf({ kind: "stop", label: "ignore", confirmed: true })).toBe("stopped")
    expect(answerOf({ kind: "detour", label: "ignore", confirmed: true })).toBe("fine")
    expect(answerOf({ kind: "stop", label: "traffic_light", confirmed: true })).toBe("traffic_light")
    expect(answerOf({ kind: "stop", label: null, confirmed: false })).toBeNull()
  })

  it("never offers an answer that would read back as another one", () => {
    for (const kind of ["stop", "detour", "skipped_segment", "reversed", "slow_segment"]) {
      // "Něco jiného" is saved like "ignore" on purpose: it only carries a note.
      const offered = answersForKind(kind).filter((id: AnswerId) => id !== "other")
      const readBack = offered.map((id: AnswerId) => {
        const body = answerToUpdate(id, false)
        return answerOf({ kind, label: body.label ?? null, confirmed: true })
      })
      expect(readBack).toEqual(offered)
    }
  })

  it("asks only about events nobody has answered", () => {
    const events = [
      { id: 1, confirmed: false, label: null },
      { id: 2, confirmed: true, label: "blocked" },
      { id: 3, confirmed: false, label: "ignore" },
    ] as unknown as Parameters<typeof eventsToAsk>[0]
    expect(eventsToAsk(events).map((event) => event.id)).toEqual([1])
  })
})

describe("formatting", () => {
  it("formats durations and distances the Czech way", () => {
    expect(formatDuration(3725)).toBe("1:02:05")
    expect(formatDuration(125)).toBe("2:05")
    expect(formatDuration(null)).toBe("–")
    expect(formatKm(10.24)).toBe("10,2 km")
    expect(formatKm(undefined)).toBe("–")
  })

  it("reads numeric metrics only", () => {
    expect(metricNumber({ a: 1, b: "x", c: null }, "a")).toBe(1)
    expect(metricNumber({ b: "x" }, "b")).toBeNull()
    expect(metricNumber(null, "a")).toBeNull()
  })
})

describe("own words and context", () => {
  it("keeps a note with an answer that teaches nothing", () => {
    expect(answerToUpdate("other", true, "  Zavazoval jsem boty ")).toEqual({
      label: "ignore",
      confirmed: true,
      permanence: null,
      note: "Zavazoval jsem boty",
    })
    expect(answerToUpdate("other", false, "   ")).toEqual({
      label: "ignore",
      confirmed: true,
      permanence: null,
    })
  })

  it("offers an own answer for every kind of question", () => {
    for (const kind of ["stop", "detour", "slow_segment", "whatever"]) {
      expect(answersForKind(kind)).toContain("other")
    }
  })

  it("says when in the run an event happened and what the map knows about the spot", () => {
    expect(eventWhen({ t_s: 754 })).toBe("Po 12:34 od startu")
    expect(contextHint("level_crossing")).toBe("V mapě je tu poblíž železniční přejezd.")
    expect(contextHint("other")).toBeNull()
    expect(contextHint(null)).toBeNull()
  })
})
