import { describe, expect, it } from "vitest"
import { formatMinWidthChip, formatRoutesCountHeadline, RESULTS_COPY } from "./copy"

describe("formatMinWidthChip", () => {
  it("names the width the job asked for, with a decimal comma", () => {
    expect(formatMinWidthChip(1.5)).toBe("Min. šířka cest: 1,5 m")
    expect(formatMinWidthChip(2)).toBe("Min. šířka cest: 2 m")
  })
})

describe("Czech counts", () => {
  it("bends the verb and the noun by the number", () => {
    expect([1, 3, 5].map(formatRoutesCountHeadline)).toEqual([
      "Nalezena 1 trasa",
      "Nalezeny 3 trasy",
      "Nalezeno 5 tras",
    ])
    expect([1, 4, 5].map(RESULTS_COPY.selected.learnedItems)).toEqual([
      "Zohledněn 1 poznatek z dřívějších běhů",
      "Zohledněny 4 poznatky z dřívějších běhů",
      "Zohledněno 5 poznatků z dřívějších běhů",
    ])
  })
})
