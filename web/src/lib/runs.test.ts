import { describe, expect, it } from "vitest"
import {
  answerOf,
  answerToUpdate,
  answersForKind,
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
      const readBack = answersForKind(kind).map((id: AnswerId) => {
        const body = answerToUpdate(id, false)
        return answerOf({ kind, label: body.label ?? null, confirmed: true })
      })
      expect(readBack).toEqual(answersForKind(kind))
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
