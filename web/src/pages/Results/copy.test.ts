import { describe, expect, it } from "vitest"
import { formatMinWidthChip } from "./copy"

describe("formatMinWidthChip", () => {
  it("names the width the job asked for, with a decimal comma", () => {
    expect(formatMinWidthChip(1.5)).toBe("Min. šířka cest: 1,5 m")
    expect(formatMinWidthChip(2)).toBe("Min. šířka cest: 2 m")
  })
})
