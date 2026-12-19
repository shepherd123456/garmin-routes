import { describe, expect, it } from "vitest"
import { ApiError } from "./api"
import {
  fileTypeError,
  friendlyAnalysisError,
  friendlyError,
  type FriendlyError,
} from "./friendlyError"

function apiError(status: number, detail: unknown): ApiError {
  // detail is the server's whole error body (FastAPI: {"detail": ...})
  return new ApiError(status, "ignored", { detail: { detail } })
}

const PYDANTIC_422 = [
  { type: "missing", loc: ["body", "file"], msg: "Field required", input: null },
]

const CASES: [string, FriendlyError, FriendlyError["kind"]][] = [
  ["413", friendlyError(apiError(413, "Soubor je větší než 20 MB.")), "tooLarge"],
  ["400 empty file", friendlyError(apiError(400, "Soubor je prázdný.")), "emptyFile"],
  ["400 bad file", friendlyError(apiError(400, "V ZIPu jsem nenašel záznam aktivity.")), "badFile"],
  ["400 bad id", friendlyError(apiError(400, "Invalid run_id")), "invalid"],
  ["404", friendlyError(apiError(404, "Běh nebyl nalezen.")), "notFound"],
  ["403", friendlyError(apiError(403, "Tato funkce je ve veřejném režimu vypnutá.")), "publicMode"],
  ["409", friendlyError(apiError(409, "Tento záznam už byl potvrzen.")), "conflict"],
  ["422", friendlyError(apiError(422, PYDANTIC_422)), "invalid"],
  ["500 without a body", friendlyError(new ApiError(500, "x")), "server"],
  ["network", friendlyError(new TypeError("Failed to fetch")), "network"],
  ["analysis", friendlyAnalysisError("Záznam je poškozený."), "analysis"],
  ["analysis without a message", friendlyAnalysisError(undefined), "analysis"],
  ["file type", fileTypeError(), "badType"],
  ["default", friendlyError(new Error("boom")), "unknown"],
  ["nothing at all", friendlyError(undefined), "unknown"],
]

function visibleText(card: FriendlyError): string {
  return [card.title, card.action, ...card.hints, card.retryLabel, card.guideLabel].join(" ")
}

describe("friendlyError", () => {
  it.each(CASES)("%s gives a plain card with both buttons", (_name, card, kind) => {
    expect(card.kind).toBe(kind)
    expect(card.title.length).toBeGreaterThan(0)
    expect(card.action.length).toBeGreaterThan(0)
    expect(card.retryLabel).toBe("Zkusit znovu")
    expect(card.guideLabel).toBe("Otevřít návod")
    expect(card.guideHref).toBe("/?navod=1")
    const text = visibleText(card)
    expect(text).not.toContain("undefined")
    expect(text).not.toContain("{")
    expect(text).not.toMatch(/\b(4|5)\d\d\b/)
    expect(text).not.toContain("Field required")
    expect(text).not.toContain("Invalid")
  })

  it("tells the network failure in plain words", () => {
    expect(friendlyError(new TypeError("Failed to fetch")).title).toBe(
      "Nepodařilo se spojit s aplikací.",
    )
  })

  it("shows the server's own Czech message where it helps", () => {
    expect(friendlyError(apiError(400, "V ZIPu jsem nenašel záznam aktivity.")).title).toBe(
      "V ZIPu jsem nenašel záznam aktivity.",
    )
    const analysis = friendlyAnalysisError("Záznam je poškozený.")
    expect(analysis.title).toBe("Záznam je poškozený.")
    expect(analysis.hints.length).toBeGreaterThan(0)
  })

  it("never shows raw JSON coming from the server", () => {
    expect(friendlyAnalysisError('{"detail": "x"}').title).toBe("Rozbor záznamu selhal.")
    expect(friendlyError(apiError(409, { nested: true })).title).toBe("Tohle teď udělat nejde.")
  })

  it("takes a page's own text for a missing item", () => {
    expect(friendlyError(apiError(404, "x"), { notFound: "Tenhle běh neexistuje." }).title).toBe(
      "Tenhle běh neexistuje.",
    )
  })
})
