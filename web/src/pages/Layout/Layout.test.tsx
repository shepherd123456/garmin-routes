import { render, screen } from "@testing-library/react"
import userEvent from "@testing-library/user-event"
import { MemoryRouter, Route, Routes } from "react-router"
import { beforeEach, describe, expect, it } from "vitest"
import { useUiStore } from "@/stores/ui"
import Layout from "./index"

describe("Layout", () => {
  beforeEach(() => {
    localStorage.clear()
    document.documentElement.classList.remove("dark")
    useUiStore.setState(useUiStore.getInitialState(), true)
  })

  it("renders navigation links and toggles dark mode", async () => {
    const user = userEvent.setup()
    render(
      <MemoryRouter initialEntries={["/"]}>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<div>Generate Home</div>} />
            <Route path="data" element={<div>Data View</div>} />
          </Route>
        </Routes>
      </MemoryRouter>,
    )

    expect(screen.getByText("garmin-routes")).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /generovat/i })).toHaveAttribute("href", "/")
    expect(screen.getByRole("link", { name: /moje trasy/i })).toHaveAttribute(
      "href",
      "/routes",
    )
    expect(screen.getByRole("link", { name: /nahrát běh/i })).toHaveAttribute(
      "href",
      "/upload",
    )
    expect(screen.getByRole("link", { name: /co se naučilo/i })).toHaveAttribute(
      "href",
      "/learned",
    )
    expect(screen.getByRole("link", { name: /^data$/i })).toHaveAttribute("href", "/data")
    expect(screen.getByText("Generate Home")).toBeInTheDocument()

    const toggle = screen.getByRole("button", { name: /switch to dark mode/i })
    await user.click(toggle)

    expect(useUiStore.getState().theme).toBe("dark")
    expect(document.documentElement.classList.contains("dark")).toBe(true)
    expect(
      screen.getByRole("button", { name: /switch to light mode/i }),
    ).toBeInTheDocument()
  })
})
