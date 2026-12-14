import { render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router"
import { describe, expect, it } from "vitest"
import { GuidePage } from "./index"

function renderGuide() {
  return render(
    <MemoryRouter>
      <GuidePage />
    </MemoryRouter>,
  )
}

describe("GuidePage", () => {
  it("shows the four parts of the whole process", () => {
    renderGuide()
    expect(screen.getByRole("heading", { name: "Celý postup ve 4 krocích" })).toBeInTheDocument()
    expect(screen.getByRole("heading", { name: "1. Vygeneruj trasu" })).toBeInTheDocument()
    expect(
      screen.getByRole("heading", { name: "4. Aplikace se učí a příště trasu vylepší" }),
    ).toBeInTheDocument()
  })

  it("renders the five steps from the watch to the app", () => {
    renderGuide()
    const steps = within(
      screen.getByRole("list", { name: "Jak dostanu běh z hodinek do aplikace" }),
    ).getAllByTestId("guide-step")
    expect(steps).toHaveLength(5)
    expect(steps[3]).toHaveTextContent("Exportovat originál")
    expect(steps[4]).toHaveTextContent("Soubor nerozbaluj.")
  })

  it("opens Garmin Connect in a new window, safely", () => {
    renderGuide()
    const link = screen.getByRole("link", { name: "Otevřít Garmin Connect" })
    expect(link).toHaveAttribute("href", "https://connect.garmin.com")
    expect(link).toHaveAttribute("target", "_blank")
    expect(link.getAttribute("rel")).toContain("noopener")
  })

  it("has the phone, cable and what-if help", () => {
    renderGuide()
    expect(screen.getByRole("heading", { name: "Mám to jen v telefonu" })).toBeInTheDocument()
    expect(screen.getByText("Starší hodinky: přes USB kabel")).toBeInTheDocument()
    expect(screen.getByText("Nevidím ozubené kolečko")).toBeInTheDocument()
    expect(screen.getByText("Soubor je moc velký")).toBeInTheDocument()
  })
})
