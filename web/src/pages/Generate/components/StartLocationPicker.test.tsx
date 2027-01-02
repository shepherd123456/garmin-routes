import "@testing-library/jest-dom/vitest"
import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { afterEach, describe, expect, it, vi } from "vitest"
import * as api from "@/lib/api"
import { copy } from "@/lib/copy"
import { StartLocationPicker } from "./StartLocationPicker"

vi.mock("@/components/map", () => ({ MapView: () => <div /> }))

async function searchFinding(approximate: boolean) {
  vi.spyOn(api, "geocodeAddress").mockResolvedValue([
    { label: "Dolni Lhota", lat: 10.5, lon: 20.25, country_code: "cz", approximate },
  ])
  render(
    <QueryClientProvider client={new QueryClient()}>
      <StartLocationPicker value={null} country="cz" onChange={() => {}} />
    </QueryClientProvider>,
  )
  await userEvent.type(screen.getByRole("textbox"), "Zahradni 18, Dolni Lhota{Enter}")
  await screen.findByText("Dolni Lhota")
}

describe("StartLocationPicker", () => {
  afterEach(() => {
    cleanup()
    vi.restoreAllMocks()
  })

  it("says when only the street or the town was found", async () => {
    await searchFinding(true)
    expect(screen.getByText(copy.generate.start.approximateHint)).toBeInTheDocument()
  })

  it("keeps quiet about an exact result", async () => {
    await searchFinding(false)
    expect(screen.queryByText(copy.generate.start.approximateHint)).not.toBeInTheDocument()
  })
})
